import json

import networkx as nx
from z3 import *
from itertools import combinations
from detect_flowConflict import detector_T1
from detect_networkConflict import detector_T2
from resolution import Resolver


class OSPF_resolver:
    def __init__(self, network_data, config_data=None):
        self.network_data = network_data
        self.dectorT1 = detector_T1()
        self.dectorT2 = detector_T2(config_data)


    def resolve_allTRGs(self, intents):
        check_result, _, _ = self.dectorT1.detectorOSPF.detect_path_selection(intents, self.network_data['topology'])
        print('all intents', intents)
        print('allTRGs check result', check_result)

    def resolve_sdTRGs(self, intents):
        graph = nx.DiGraph()
        for edge in self.network_data['topology']['links']:
            node1 = edge['node1']['name']
            node2 = edge['node2']['name']
            # print('edge', edge, node1, node2)
            graph.add_edge(node1, node2, weight=1)
            graph.add_edge(node2, node1, weight=1)

        check_result, _ = self.dectorT1.detectorOSPF.detect_reachability(intents, self.network_data['topology'])
        print('sd intents', intents)
        print('sdTRGs check result', check_result)



    def resolve_OSPF(self, intents):
        pri_intents = {}
        pri_intents['priority1'] = {}
        pri_intents['priority2'] = {}
        for intent_id, intent in intents.items():
            if intent[1] in ['path_preference', 'simple', 'Any_path', 'ECMP', 'static', 'static_route']:
                pri_intents['priority2'][intent_id] = intent
            elif intent[1] in ['reachability', 'blocked', 'waypoint']:
                pri_intents['priority1'][intent_id] = intent
            elif intent[0] == 'Static':
                pri_intents['priority2'][intent_id] = intent

        print('pri_intents', pri_intents)
        resolver = Resolver(pri_intents, self.network_data)
        resolution_results = resolver.analyze(self.dectorT1, self.dectorT2)
        print(json.dumps(resolution_results, indent=4))

        #check_result = self.check_satisfiability(pri_intents['priority3'])
        #print('check result', check_result)


