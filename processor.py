#!/usr/bin/env python3
"""
可满足性检测的对接脚本
"""

import json
import sys
import os
# from detect_conflict import detect_conflict


class Processor:
    def __init__(self, intents_data, topology_data, detectorT1, detectorT2):
        self.intents = intents_data
        self.topology = topology_data
        self.total_intents = len(intents_data)
        self.detectorT1 = detectorT1
        self.detectorT2 = detectorT2
        
        self.intent_ids = list(intents_data.keys())
        self.id_to_index = {intent_id: idx + 1 for idx, intent_id in enumerate(self.intent_ids)}
        self.index_to_id = {idx + 1: intent_id for idx, intent_id in enumerate(self.intent_ids)}
    
        self.check_cache = {}

    def classify_intents_trgs(self, intents):
        #print('!!!intents', intents)
        classifications = {}
        for intent_id, intent in intents.items():
            if intent[1] in ['path_preference', 'simple', 'any_path', 'ECMP']:
                if 'allTRG' not in classifications:
                    classifications['allTRG'] = {}
                    classifications['allTRG'][intent_id] = intent
                else:
                    classifications['allTRG'][intent_id] = intent
            elif intent[1] in ['reachability', 'blocked']:
                src = intent[2]
                dst = intent[3]
                key = f'sdTRG_{src}_{dst}'
                if key not in list(classifications.keys()):
                    classifications[key] = {}
                    classifications[key][intent_id] = intent
                else:
                    classifications[key][intent_id] = intent
            else:
                dst = intent[2]
                key = f'dTRG_{dst}'
                if key not in list(classifications.keys()):
                    classifications[key] = {}
                    classifications[key][intent_id] = intent
                else:
                    classifications[key][intent_id] = intent
                static_route = [intent[1], intent[2], intent[3]]
                #self.detectorT2.get_originalTRG(static_route, self.topology, 'OSPF')
        return classifications

    def check_satisfiability(self, intents):
        intents_trgs = self.classify_intents_trgs(intents)
        #print('intents_trgs', intents_trgs)
        for trg_type, intents_trg in intents_trgs.items():
            if trg_type == 'allTRG':
                #print('intent_trg', intents_trg)
                flow_level_satisfiability = self.detectorT1.detectorOSPF.detect_path_selection(intents_trg, self.topology)
                #print('flow_level_satisfiability', flow_level_satisfiability)
                if not flow_level_satisfiability:
                    return False
            elif 'sdTRG' in trg_type:
                #print('intent_sdtrg', intents_trg)
                flow_level_satisfiability = self.detectorT1.detectorOSPF.detect_reachability(intents_trg, self.topology)
                #print(' flow_level_satisfiability',  flow_level_satisfiability)
                if not flow_level_satisfiability:
                    return False
            elif 'dTRG' in trg_type:
                flow_level_satisfiability, operations = self.detectorT1.detectorOSPF.detect_staticroute(intents_trg, self.topology)
                #print('operations', operations)
                if not flow_level_satisfiability:
                    return False
                if len(list(intents_trg.keys())) >= 2:
                    return False
                # dst = trg_type.split('_')[1]
                # src = None
                # network_level_conflict, _, _ = self.detectorT2.detect_networkConflict(operations, src, dst, 'OSPF')
                # if network_level_conflict:
                #     return False
        return True

    def check(self, intent_indices):
        if not intent_indices:
            return True, None
            
        cache_key = frozenset(intent_indices)
        if cache_key in self.check_cache:
            return self.check_cache[cache_key]
            
        selected_intents = {}
        for idx in intent_indices:
            if idx in self.index_to_id:
                intent_id = self.index_to_id[idx]
                selected_intents[intent_id] = self.intents[intent_id]
        
        try:
            is_satisfiable = self.check_satisfiability(selected_intents)
            
            self.check_cache[cache_key] = (is_satisfiable, None)
            return is_satisfiable, None
            
        except Exception as e:
            self.check_cache[cache_key] = (False, None)
            return False, None


    def get_intent_id_from_index(self, index):
        return self.index_to_id.get(index)
    
    def get_index_from_intent_id(self, intent_id):
        return self.id_to_index.get(intent_id)
    
    def get_intent_by_id(self, intent_id):
        return self.intents.get(intent_id) 