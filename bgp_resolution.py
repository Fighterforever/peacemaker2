import networkx as nx
from z3 import *
from itertools import combinations
from detect_flowConflict import detector_T1


class BGP_resolver:
    def __init__(self, topology):
        self.topology = topology
        self.dectorT1 = detector_T1()

    def classify_intents_trgs(self, intents):
        classifications = {}
        for intent_id, intent in intents.items():
            intent_type = intent[1]
            if intent_type in ['static', 'static_route']:
                key = 'sdTRG'
                if key not in classifications:
                    classifications[key] = {}
                classifications[key][intent_id] = intent
            else:
                dst = intent[3]
                key = f'dTRG{dst}'
                if key not in classifications:
                    classifications[key] = {}
                classifications[key][intent_id] = intent
        return classifications

    def resolve_dTRGs(self, intents):
        check_result = self.dectorT1.detectorBGP.detect_intents(intents, self.topology)
        print('bgp dTRG', check_result)


    def resolve_BGP(self, intents):
        intents_trgs = self.classify_intents_trgs(intents)
        for trg_type, intents_trg in intents_trgs.items():
            resolution_sdTRGs = self.resolve_dTRGs(intents_trg)

