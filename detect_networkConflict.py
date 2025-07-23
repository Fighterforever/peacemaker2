import json
import re

import networkx as nx
from z3 import *
from itertools import combinations
from etg_functions_standalone import Get_dETG, Get_sdETG

class detector_T2:
    def __init__(self): #, configs
        self.network_intents = ['no loop']
        #self.current_configs = configs
        self.originalTRG = None

    def get_originalTRG(self, static_route, topology, protocol):
        dst = static_route[1]
        node = static_route[2]
        next_hop = static_route[0]
        dst_ip = self.get_nodeIP(self.current_configs[dst])
        #src_ip = self.get_nodeIP(self.current_configs[node])
        self.originalTRG = Get_dETG(dst_ip, self.current_configs)
        neighbors = self.getNeighbors(node, topology)
        for neighbor in neighbors:
            if neighbor == next_hop:
                continue

            trg_edge = (f'{node}.{protocol}.OUT', f'{neighbor}.{protocol}.IN')
            #print('trg_edge', trg_edge)
            self.originalTRG = self.remove_edge_trg(self.originalTRG, trg_edge)


    def getNeighbors(self, node, topology):
        neighbors = []
        for edge in topology['links']:
            #print('edge', edge)
            node1 = edge['node1']['name']
            node2 = edge['node2']['name']
            if node1 == node:
                neighbors.append(node2)
            elif node2 == node:
                neighbors.append(node1)
        return neighbors

    def add_edge_trg(self, originalTRG, trg_edge, protocol):
        node1 = trg_edge[0]
        node2 = trg_edge[1]
        for link in originalTRG['edges']:
            if link['node1'] == node1 and link['node2'] == node2:
                return originalTRG
        edge = {}
        edge['node1'] = node1
        edge['node2'] = node2
        if protocol == 'OSPF':
            edge['cost'] = 1
        originalTRG['edges'].append(edge)
        return originalTRG

    def remove_edge_trg(self, originalTRG, trg_edge):
        temp_trg = {}
        temp_trg['edges'] = []
        trgnode1 = trg_edge[0]
        trgnode2 = trg_edge[1]
        print('remove edge', trg_edge)
        for link in originalTRG['edges']:
            node1 = link['node1']
            node2 = link['node2']
            if trgnode1 == node1 and trgnode2 == node2:
                continue
            temp_trg['edges'].append(link)
        return temp_trg

    def update_TRG(self, originalTRG, operations, protocol):
        for edge, operation in operations.items():
            #"rb.OSPF.OUT"
            nodes = edge.split('_')
            node1 = nodes[0]
            node2 = nodes[-1]
            trg_edge = (f'{node1}.{protocol}.OUT', f'{node2}.{protocol}.IN')
            if operation[1] in ['retain', 'highPreference', 'lowPreference']:
                originalTRG = self.add_edge_trg(originalTRG, trg_edge, protocol)
            elif operation[1] == 'prune':
                originalTRG = self.remove_edge_trg(originalTRG, trg_edge)
        return originalTRG

    def get_nodeIP(self, config):

        pattern = r'interface lo0\s*\n\s*ip address (\d+\.\d+\.\d+\.\d+) (\d+\.\d+\.\d+\.\d+)'
        match = re.search(pattern, config)

        if match:
            ip_address = match.group(1)
            return f"{ip_address}/24"

        return None


    def detect_networkConflict(self, operations, src, dst, protocol):
        originalTRG = None

        if src and dst:
            originalTRG = Get_sdETG(src, dst, self.current_configs)
        elif not src and dst:
            #print('dst', dst)
            originalTRG = self.originalTRG


        # with open('./originalTRG.json', 'w') as f:
        #     json.dump(originalTRG, f, indent=4)

        updateTRG = self.update_TRG(originalTRG, operations, protocol)
        # with open('./updateTRG.json', 'w') as f:
        #     json.dump(updateTRG, f, indent=4)

        #print('updateTRG', type(updateTRG))

        G = nx.DiGraph()

        for edge in updateTRG['edges']:
            G.add_edge(edge['node1'], edge['node2'], weight=edge['cost'])

        #print('graph', graph.edges())

        for intent in self.network_intents:
            if intent == 'no loop':
                if nx.is_directed_acyclic_graph(G):
                    #print('not loop')
                    return False, None, intent
                else:
                    #print('loop!!!')
                    return True, originalTRG, intent

