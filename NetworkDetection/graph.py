#!/usr/bin/env python3
import re
from typing import Dict, List, Set, Optional, Tuple, Any
from enum import Enum
from collections import defaultdict
from .ip_utils import Ip, IpWildcard, Prefix

class DeviceType(Enum):
    ROUTER = "ROUTER"
    SWITCH = "SWITCH"
    HOST = "HOST"

class Protocol(Enum):
    BGP = "BGP"
    OSPF = "OSPF"
    STATIC = "STATIC"
    CONNECTED = "CONNECTED"

class InterfaceAddress:
    def __init__(self, ip: str, prefix_length: int = 24):
        self.ip = ip
        self.prefix_length = prefix_length
    
    def __str__(self):
        return f"{self.ip}/{self.prefix_length}"

class Interface:
    def __init__(self, name: str, address: Optional['InterfaceAddress'] = None, 
                 prefix_length: int = 24, active: bool = True):
        self.name = name
        self.address = address
        self.prefix_length = prefix_length
        self.active = active
        self.ospf_enabled = False
        self.ospf_cost = 1
        self.outgoing_filter = None
        self.incoming_filter = None
    
    def get_address(self):
        if self.address:
            return self.address.ip
        return None
    
    def get_prefix(self):
        if self.address:
            return str(self.address)
        return None
    
    def get_prefix_length(self):
        return self.prefix_length
    
    def get_network(self):
        if self.address:
            import ipaddress
            try:
                network = ipaddress.IPv4Network(f"{self.address.ip}/{self.prefix_length}", strict=False)
                return str(network.network_address)
            except:
                pass
        return None
    
    def get_prefix_obj(self) -> Optional[Prefix]:
        if self.address:
            try:
                return Prefix.parse(str(self.address))
            except Exception:
                return None
        return None
    
    def set_ospf_cost(self, cost: int):
        self.ospf_cost = cost
    
    def get_ospf_cost(self):
        return self.ospf_cost
    
    def get_outgoing_filter(self):
        return self.outgoing_filter
    
    def set_outgoing_filter(self, filter_obj):
        self.outgoing_filter = filter_obj
    
    def set_address(self, address: str):
        if isinstance(address, str):
            try:
                if '/' in address:
                    ip, prefix_len = address.split('/')
                    self.address = InterfaceAddress(ip, int(prefix_len))
                else:
                    self.address = InterfaceAddress(address, 24)
            except:
                self.address = InterfaceAddress(address, 24)
        else:
            self.address = address
    
    def get_incoming_filter(self):
        return self.incoming_filter
    
    def set_incoming_filter(self, filter_obj):
        self.incoming_filter = filter_obj

class BgpPeerConfig:
    def __init__(self, neighbor_ip: str, remote_as: int):
        self.neighbor_ip = neighbor_ip
        self.remote_as = remote_as
        self.local_as = None
        self.import_policy = None
        self.export_policy = None

class OspfProcess:
    def __init__(self, process_id: int = 1):
        self.process_id = process_id
        self.areas = {}
        self.export_policy = None

class BgpProcess:
    def __init__(self, local_as: int):
        self.local_as = local_as
        self.neighbors = {}
        self.networks = []

class StaticRoute:
    UNSET_NEXT_HOP_INTERFACE = "unset"
    UNSET_ROUTE_NEXT_HOP_IP = "0.0.0.0"
    
    def __init__(self, network: str, mask: str = None, next_hop_ip: str = None, 
                 next_hop_interface: str = None, distance: int = 1):
        self.network = network
        self.mask = mask
        self.next_hop_ip = next_hop_ip if next_hop_ip else self.UNSET_ROUTE_NEXT_HOP_IP
        self.next_hop_interface = next_hop_interface if next_hop_interface else self.UNSET_NEXT_HOP_INTERFACE
        self.administrative_distance = distance
        self.metric = 0 # In this model, the metric for static routes is not as critical as AD.
    
    def is_interface_route(self) -> bool:
        return self.next_hop_interface != self.UNSET_NEXT_HOP_INTERFACE
    
    def __str__(self):
        return f"StaticRoute{{network={self.network}/{self.mask if self.mask else '24'}, nextHop={self.next_hop_ip}, AD={self.administrative_distance}}}"

class Vrf:
    def __init__(self, name: str = "default"):
        self.name = name
        self.bgp_process = None
        self.ospf_process = None
        self.static_routes = []

class Configuration:
    def __init__(self, hostname: str):
        self.hostname = hostname
        self.interfaces: Dict[str, Interface] = {}
        self.vrfs: Dict[str, Vrf] = {"default": Vrf("default")}
        self.routing_policies: Dict[str, any] = {}
        self.route_maps: Dict[str, any] = {}  
        self.ip_access_lists: Dict[str, any] = {}  
        self.device_type = DeviceType.ROUTER
    
    def get_hostname(self):
        return self.hostname
    
    def get_device_type(self):
        return self.device_type
    
    def set_device_type(self, device_type: DeviceType):
        self.device_type = device_type
    
    def get_all_interfaces(self):
        return self.interfaces
    
    def add_interface(self, interface: Interface):
        self.interfaces[interface.name] = interface
    
    def get_default_vrf(self):
        return self.vrfs["default"]

class GraphEdge:
    def __init__(self, start_intf: Optional[Interface], end_intf: Optional[Interface],
                 router: str, peer: Optional[str], is_abstract: bool = False, is_null_edge: bool = False):
        self.start = start_intf
        self.end = end_intf
        self.router = router
        self.peer = peer
        self.is_abstract = is_abstract
        self.is_null_edge = is_null_edge
    
    def get_start(self):
        return self.start
    
    def get_end(self):
        return self.end
    
    def get_router(self):
        return self.router
    
    def get_peer(self):
        return self.peer

class Graph:
    
    def __init__(self, configurations: Optional[Dict[str, Configuration]] = None):
        """初始化图对象"""
        self.configurations = configurations or {}
        self.routers = set(self.configurations.keys())
        
        self.edge_map: Dict[str, List[GraphEdge]] = {}
        self.all_edges: Set[GraphEdge] = set()
        self.all_real_edges: Set[GraphEdge] = set()
        self.other_end: Dict[GraphEdge, GraphEdge] = {}
        
        self.neighbors: Dict[str, Set[str]] = {}
        self.ibgp_neighbors: Dict[str, Set[str]] = {}
        self.ebgp_neighbors: Dict[str, Set[str]] = {}
        
        self.static_routes = {} 
        self.null_static_routes = {}  
        self.has_static_route_with_dynamic_next_hop = False  
        self.neighbor_to_edge = {}  
        
        self.area_ids: Dict[str, Set[int]] = {}
        self.domain_map: Dict[str, int] = {}
        self.domain_map_inverse: Dict[int, Set[str]] = {}

        if self.configurations:
            self._init_graph()
            self._init_static_routes()
            self._add_null_route_edges()
            self._init_bgp_neighbors()
            self._init_areas()
    
    def get_configurations(self):
        return self.configurations
    
    def get_edge_map(self):
        return self.edge_map
    
    def get_ibgp_neighbors(self):
        return self.ibgp_neighbors
    
    def get_ebgp_neighbors(self):
        return self.ebgp_neighbors
    
    def _init_graph(self):
        for router in self.routers:
            self.edge_map[router] = []
            self.neighbors[router] = set()
        
        prefix_interfaces = defaultdict(list)
        
        for router_name, config in self.configurations.items():
            for intf_name, intf in config.get_all_interfaces().items():
                if intf_name.lower().startswith('loopback') or not intf.active:
                    continue
                
                intf_addr = intf.get_address()
                if not intf_addr:
                    continue
                
                try:
                    if hasattr(intf, 'address') and intf.address:
                        ip_str = intf.address.ip
                        prefix_len = intf.address.prefix_length
                        prefix = Prefix.parse(f"{ip_str}/{prefix_len}")
                        network_key = f"{prefix.get_start_ip()}/{prefix_len}"
                        prefix_interfaces[network_key].append({
                            'router': router_name,
                            'interface': intf,
                            'interface_name': intf_name
                        })
                        if router_name in ("Mexico", "Belize", "NodeID15"):
                            print(f"[GRAPH] IF {router_name}.{intf_name} addr={ip_str}/{prefix_len} network_key={network_key}")
                except Exception as e:
                    if router_name in ("Mexico", "Belize", "NodeID15"):
                        print(f"[GRAPH][WARN] parse_prefix_failed {router_name}.{intf_name} addr={intf_addr} err={e}")
                    continue
        
        for prefix_str, interfaces in prefix_interfaces.items():
            if len(interfaces) < 2:
                continue 
            
            # 调试：若该网段包含 Mexico/Belize/NodeID15，打印分组情况
            try:
                if any(i['router'] in ("Mexico", "Belize", "NodeID15") for i in interfaces):
                    members = ", ".join([f"{i['router']}.{i['interface_name']}" for i in interfaces])
                    print(f"[GRAPH] group {prefix_str}: {members}")
            except Exception:
                pass

            for i, intf1_info in enumerate(interfaces):
                for j, intf2_info in enumerate(interfaces):
                    if i >= j:  
                        continue
                    
                    router1 = intf1_info['router']
                    intf1 = intf1_info['interface']
                    intf1_name = intf1_info['interface_name']
                    
                    router2 = intf2_info['router']
                    intf2 = intf2_info['interface']
                    intf2_name = intf2_info['interface_name']
                    
                    edge1 = GraphEdge(intf1, intf2, router1, router2)
                    edge2 = GraphEdge(intf2, intf1, router2, router1)
                    
                    self.edge_map[router1].append(edge1)
                    self.edge_map[router2].append(edge2)
                    
                    self.all_edges.add(edge1)
                    self.all_edges.add(edge2)
                    self.all_real_edges.add(edge1)
                    self.all_real_edges.add(edge2)
                    
                    self.other_end[edge1] = edge2
                    self.other_end[edge2] = edge1
                    
                    self.neighbors[router1].add(router2)
                    self.neighbors[router2].add(router1)
        
        for router_name, config in self.configurations.items():
            for intf_name, intf in config.get_all_interfaces().items():
                if intf_name.lower().startswith('loopback') or not intf.active:
                    continue
                
                if not intf.get_address():
                    continue
                
                has_connection = False
                for edge in self.edge_map[router_name]:
                    if edge.get_start() == intf:
                        has_connection = True
                        break
                
                if not has_connection:
                    null_edge = GraphEdge(intf, None, router_name, None)
                    self.edge_map[router_name].append(null_edge)
                    self.all_edges.add(null_edge)
                    self.all_real_edges.add(null_edge)
    
    def get_static_routes(self):
        return self.static_routes
    
    def _init_static_routes(self):
        for router, config in self.configurations.items():
            interface_route_map = {}
            self.static_routes[router] = interface_route_map
            self.null_static_routes[router] = []
            
            for static_route in config.get_default_vrf().static_routes:
                some_interface = False
                matched_interfaces = []  # 收集所有匹配的接口
                
                for graph_edge in self.edge_map.get(router, []):
                    here = graph_edge.start  
                    there = graph_edge.end   
                    
                    if here is None:
                        continue
                    
                    here_name = here.name
                    
                    # 检查接口名称匹配
                    if here_name == static_route.next_hop_interface:
                        matched_interfaces.append((here_name, 'interface_name'))
                        some_interface = True
                    
                    # 检查下一跳IP匹配 - 可以通过本地接口到达
                    next_hop_ip = static_route.next_hop_ip
                    if here is not None and here.get_address() is not None:
                        here_addr = here.get_address()
                        # 检查下一跳IP是否在本地接口的网段内
                        try:
                            if '/' in here_addr:
                                here_network, here_prefix = here_addr.split('/')
                                here_prefix_len = int(here_prefix)
                            else:
                                here_network = here_addr
                                here_prefix_len = 24  # 默认假设 /24
                            
                            # 简单的网段检查：比较前三个字节
                            here_parts = here_network.split('.')[:3]
                            next_hop_parts = next_hop_ip.split('.')[:3]
                            
                            if here_parts == next_hop_parts:
                                print(f"[DEBUG] 静态路由匹配: {router} 的 {here_name}({here_addr}) 可以到达下一跳 {next_hop_ip}")
                                matched_interfaces.append((here_name, 'next_hop_reachable'))
                                some_interface = True
                        except:
                            pass
                    
                    # 检查对端接口IP直接匹配（保留原有逻辑）
                    if (there is not None and 
                        there.get_address() is not None and 
                        there.get_address() == next_hop_ip):
                        matched_interfaces.append((here_name, 'next_hop_ip'))
                        some_interface = True
                
                # 只选择最佳匹配的接口，避免重复
                if matched_interfaces:
                    # 优先级：接口名称匹配 > 直接IP匹配 > 可达性匹配
                    best_match = None
                    for intf_name, match_type in matched_interfaces:
                        if match_type == 'interface_name':
                            best_match = intf_name
                            break
                    
                    if not best_match:
                        # 寻找直接IP匹配
                        for intf_name, match_type in matched_interfaces:
                            if match_type == 'next_hop_ip':
                                best_match = intf_name
                                break
                    
                    if not best_match:
                        # 最后选择可达性匹配
                        for intf_name, match_type in matched_interfaces:
                            if match_type == 'next_hop_reachable':
                                best_match = intf_name
                                break
                    
                    # 只为选中的接口添加静态路由
                    print(f"[DEBUG] 为 {router} 的静态路由选择接口: {best_match} (下一跳: {static_route.next_hop_ip})")
                    if best_match not in interface_route_map:
                        interface_route_map[best_match] = []
                    interface_route_map[best_match].append(static_route)
                
                if self._is_null_routed(static_route):
                    self.null_static_routes[router].append(static_route)
                
                if not some_interface and not self._is_null_routed(static_route):
                    self.has_static_route_with_dynamic_next_hop = True
                    
                    # 为没有匹配接口的静态路由创建虚拟边
                    interface_name = f"virtual_{static_route.next_hop_ip}"
                    virtual_interface = Interface(interface_name)
                    virtual_interface.active = True
                    virtual_interface.set_address(static_route.next_hop_ip)
                    
                    # 创建虚拟边
                    virtual_edge = GraphEdge(virtual_interface, None, router, None, is_null_edge=True)
                    self.all_real_edges.add(virtual_edge)
                    self.all_edges.add(virtual_edge)
                    
                    if router not in self.edge_map:
                        self.edge_map[router] = []
                    self.edge_map[router].append(virtual_edge)
                    
                    # 将静态路由添加到 static_routes 字典中
                    if interface_name not in interface_route_map:
                        interface_route_map[interface_name] = []
                    interface_route_map[interface_name].append(static_route)
    
    def _is_null_routed(self, static_route: 'StaticRoute') -> bool:
        return (static_route.next_hop_interface == "Null0" or 
                static_route.next_hop_interface == "NULL_INTERFACE_NAME")
    
    def _add_null_route_edges(self):
        for router, null_routes in self.null_static_routes.items():
            for static_route in null_routes:
                interface_name = static_route.next_hop_interface               
                null_interface = Interface(interface_name)
                null_interface.active = True
                network_prefix = static_route.network
                if '/' in network_prefix:
                    network_ip = network_prefix.split('/')[0]
                    network_prefix_len = int(network_prefix.split('/')[1])
                else:
                    network_ip = network_prefix
                    network_prefix_len = 32
                
                null_interface.set_address(f"{network_ip}/{network_prefix_len}")
                null_interface.bandwidth = 0.0
                
                if interface_name not in self.static_routes[router]:
                    self.static_routes[router][interface_name] = []
                self.static_routes[router][interface_name].append(static_route)
                
                null_edge = GraphEdge(null_interface, None, router, None, is_null_edge=True)
                self.all_real_edges.add(null_edge)
                self.all_edges.add(null_edge)
                
                if router not in self.edge_map:
                    self.edge_map[router] = []
                self.edge_map[router].append(null_edge)
    
    def _find_next_hop_router(self, next_hop_ip: str) -> Optional[str]:
        for router, config in self.configurations.items():
            for intf_name, intf in config.get_all_interfaces().items():
                if intf.get_address() == next_hop_ip:
                    return router
        return None
    
    def should_activate_next_hop_ip_route(self, route: StaticRoute, router: str) -> bool:
        matching_routes = self._longest_prefix_match(route.next_hop_ip, router)
        
        if not matching_routes:
            return False
        
        should_activate = False
        route_network = f"{route.network}/{route.mask}" if route.mask else f"{route.network}/24"
        
        for route_to_next_hop in matching_routes:
            if (route_to_next_hop['network'] != route_network or route_to_next_hop['route'] == route):
                should_activate = True
                break
        
        return should_activate
    
    def _longest_prefix_match(self, ip: str, router: str) -> List[dict]:

        matching_routes = []
        config = self.configurations.get(router)
        if not config:
            return matching_routes
        
        for intf_name, intf in config.get_all_interfaces().items():
            if intf.active and intf.get_address() and intf.get_prefix_length():
                if self._ip_in_network(ip, intf.get_address(), intf.get_prefix_length()):
                    matching_routes.append({
                        'network': f"{intf.get_network()}/{intf.get_prefix_length()}",
                        'route': 'connected',
                        'type': 'connected'
                    })
        
        for target_router, routes in self.static_routes.get(router, {}).items():
            for static_route in routes:
                route_network = f"{static_route.network}/{static_route.mask if static_route.mask else '24'}"
                if self._ip_in_network_string(ip, route_network):
                    matching_routes.append({
                        'network': route_network,
                        'route': static_route,
                        'type': 'static'
                    })
        
        if router in self.area_ids:
            for neighbor_router in self._get_ospf_neighbors(router):
                neighbor_config = self.configurations.get(neighbor_router)
                if neighbor_config:
                    for intf_name, intf in neighbor_config.get_all_interfaces().items():
                        if intf.active and intf.ospf_enabled and intf.get_address() and intf.get_prefix_length():
                            if self._ip_in_network(ip, intf.get_address(), intf.get_prefix_length()):
                                matching_routes.append({
                                    'network': f"{intf.get_network()}/{intf.get_prefix_length()}",
                                    'route': f'ospf_to_{neighbor_router}',
                                    'type': 'ospf'
                                })
        
        bgp_process = config.get_default_vrf().bgp_process
        if bgp_process:
            for network in bgp_process.networks:
                if self._ip_in_network_string(ip, network):
                    matching_routes.append({
                        'network': network,
                        'route': 'bgp_originated',
                        'type': 'bgp'
                    })
        
        return matching_routes
    
    def _ip_in_network(self, ip: str, network_ip: str, prefix_length: int) -> bool:
        import ipaddress
        try:
            ip_obj = ipaddress.IPv4Address(ip)
            network_obj = ipaddress.IPv4Network(f"{network_ip}/{prefix_length}", strict=False)
            return ip_obj in network_obj
        except:
            return False
    
    def _ip_in_network_string(self, ip: str, network_string: str) -> bool:
        import ipaddress
        try:
            ip_obj = ipaddress.IPv4Address(ip)
            network_obj = ipaddress.IPv4Network(network_string, strict=False)
            return ip_obj in network_obj
        except:
            return False
    
    def _get_ospf_neighbors(self, router: str) -> List[str]:
        neighbors = []
        for edge in self.edge_map.get(router, []):
            if edge.peer and self.is_edge_used(self.configurations[router], Protocol.OSPF, edge):
                neighbors.append(edge.peer)
        return neighbors
    
    def _init_bgp_neighbors(self):
        for router, config in self.configurations.items():
            bgp_process = config.get_default_vrf().bgp_process
            if not bgp_process:
                continue
            
            for edge in self.edge_map[router]:
                if not edge.peer:
                    continue
                
                peer_config = self.configurations.get(edge.peer)
                if not peer_config:
                    continue
                
                peer_bgp = peer_config.get_default_vrf().bgp_process
                if not peer_bgp:
                    continue
                
                for neighbor_ip, bgp_peer in bgp_process.neighbors.items():
                    if edge.end and edge.end.get_address() == neighbor_ip:
                        if bgp_peer.remote_as == bgp_process.local_as:
                            self.ibgp_neighbors[edge] = bgp_peer
                        else:
                            self.ebgp_neighbors[edge] = bgp_peer
    
    def _init_areas(self):
        for router, config in self.configurations.items():
            ospf_process = config.get_default_vrf().ospf_process
            if ospf_process:
                self.area_ids[router] = set(ospf_process.areas.keys())
    
    def is_edge_used(self, config: Configuration, protocol: Protocol, edge: GraphEdge) -> bool: 
        if hasattr(edge, 'is_null_edge') and edge.is_null_edge:
            return protocol == Protocol.STATIC
        
        interface = edge.start
        if interface and not interface.active:
            return False
        
        if interface and interface.name.startswith("iBGP-"):
            return protocol == Protocol.BGP
            
        if interface and interface.name.lower().startswith("loopback"):
            return protocol == Protocol.CONNECTED
            
        if (edge.peer is None or self._is_host(edge.peer)) and protocol == Protocol.OSPF:
            return False
        
        if protocol == Protocol.BGP:
            bgp_process = config.get_default_vrf().bgp_process
            if not bgp_process:
                return False
                
            peer_ip = edge.get_end().get_address()
            if not peer_ip:
                return False

            for neighbor_ip, peer_config in bgp_process.neighbors.items():
                if neighbor_ip == peer_ip:
                    return True
            return False
        elif protocol == Protocol.OSPF:
            ospf_process = config.get_default_vrf().ospf_process
            if ospf_process and edge.start:
                return edge.start.ospf_enabled
        elif protocol == Protocol.STATIC:
            interface = edge.start
            if interface is None:
                return False
            
            static_route_list = self.static_routes.get(config.hostname, {}).get(interface.name, [])
            result = interface.active and static_route_list is not None and len(static_route_list) > 0
            if result:
                print(f"[DEBUG] is_edge_used(STATIC): {config.hostname}的接口{interface.name} -> True (有{len(static_route_list)}条静态路由)")
            return result
        
        return True
    
    def _is_host(self, router_name: str) -> bool:
        return False
    
    @staticmethod
    def get_originated_networks(config: Configuration, protocol: Protocol) -> Set[str]:
        networks = set()
        
        if protocol == Protocol.BGP:
            bgp_process = config.get_default_vrf().bgp_process
            if bgp_process:
                networks.update(bgp_process.networks)
        
        elif protocol == Protocol.OSPF:
            ospf_process = config.get_default_vrf().ospf_process
            if ospf_process:
                for intf in config.get_all_interfaces().values():
                    if intf.ospf_enabled and intf.get_prefix():
                        networks.add(intf.get_prefix())
        
        elif protocol == Protocol.CONNECTED:
            for intf in config.get_all_interfaces().values():
                if intf.active and intf.get_address() and intf.get_prefix_length():
                    network_prefix = f"{intf.get_network()}/{intf.get_prefix_length()}"
                    networks.add(network_prefix)
        
        elif protocol == Protocol.STATIC:
            for route in config.get_default_vrf().static_routes:
                networks.add(f"{route.network}/{Graph._mask_to_prefix(route.mask)}")
        
        return networks
    
    @staticmethod
    def _mask_to_prefix(mask: str) -> int:
        mask_to_prefix_map = {
            "255.255.255.255": 32,
            "255.255.255.0": 24,
            "255.255.0.0": 16,
            "255.0.0.0": 8,
            "0.0.0.0": 0
        }
        return mask_to_prefix_map.get(mask, 24) 

    def has_static_route_with_dynamic_next_hop(self) -> bool:
        return self.has_static_route_with_dynamic_next_hop 