#!/usr/bin/env python3
"""
Topology Extractor - 从路由器配置中提取网络拓扑
从思科配置文件中分析接口连接和网络关系，构建网络拓扑
"""

import json
import ipaddress
from typing import Dict, List, Tuple, Set
from functools import lru_cache


class TopologyExtractor:
    def __init__(self, config_data: Dict):
        self.config_data = config_data
        self.configs = config_data.get("configs", {})
        self.interfaces = {}  # router_name -> {interface -> ip/mask}
        self.networks = {}    # network -> [routers_on_this_network]
        
    def extract_topology(self) -> Dict:
        """提取网络拓扑，返回标准的topo.json格式"""
        self._parse_all_interfaces()
        self._build_network_map()
        
        routers = list(self.configs.keys())
        links = self._generate_links()
        
        return {
            "routers": routers,
            "links": links
        }
    
    def _parse_all_interfaces(self):
        """解析所有路由器的接口配置"""
        for router_name, config_text in self.configs.items():
            self.interfaces[router_name] = self._parse_router_interfaces(config_text)
    
    def _parse_router_interfaces(self, config_text: str) -> Dict:
        """解析单个路由器的接口配置"""
        lines = config_text.split('\n')
        interfaces = {}
        current_interface = None
        
        for line in lines:
            line = line.strip()
            
            if line.startswith('interface '):
                current_interface = line.split()[1]
                if current_interface not in interfaces:
                    interfaces[current_interface] = {}
            elif current_interface and line.startswith('ip address '):
                parts = line.split()
                if len(parts) >= 4:
                    ip_addr = parts[2]
                    subnet_mask = parts[3]
                    interfaces[current_interface]['ip'] = ip_addr
                    interfaces[current_interface]['mask'] = subnet_mask
                    interfaces[current_interface]['network'] = self._get_network_address(ip_addr, subnet_mask)
            elif line == '!':
                current_interface = None
                
        return interfaces
    
    @staticmethod
    @lru_cache(maxsize=256)
    def _get_network_address(ip_addr: str, subnet_mask: str) -> str:
        """计算网络地址"""
        try:
            # 将子网掩码转换为CIDR格式
            mask_bits = sum(bin(int(x)).count('1') for x in subnet_mask.split('.'))
            network = ipaddress.IPv4Network(f"{ip_addr}/{mask_bits}", strict=False)
            return str(network.network_address)
        except:
            # 如果转换失败，回退到简单的网络计算
            try:
                ip_parts = [int(x) for x in ip_addr.split('.')]
                mask_parts = [int(x) for x in subnet_mask.split('.')]
                network_parts = [ip_parts[i] & mask_parts[i] for i in range(4)]
                return '.'.join(str(x) for x in network_parts)
            except:
                return ip_addr
    
    def _build_network_map(self):
        """构建网络映射：网络地址 -> 连接的路由器列表"""
        self.networks = {}
        
        for router_name, interfaces in self.interfaces.items():
            for interface_name, interface_info in interfaces.items():
                if 'network' in interface_info and not interface_name.lower().startswith('lo'):
                    # 排除loopback接口
                    network = interface_info['network']
                    if network not in self.networks:
                        self.networks[network] = []
                    if router_name not in self.networks[network]:
                        self.networks[network].append(router_name)
    
    def _generate_links(self) -> List[Dict]:
        """生成链接列表"""
        links = []
        processed_pairs = set()
        
        # 基于接口网络连接生成链接
        for network, routers in self.networks.items():
            if len(routers) >= 2:
                # 在同一网络中的路由器相互连接
                for i, router1 in enumerate(routers):
                    for router2 in routers[i+1:]:
                        pair = tuple(sorted([router1, router2]))
                        if pair not in processed_pairs:
                            links.append({
                                "node1": {"name": router1},
                                "node2": {"name": router2}
                            })
                            processed_pairs.add(pair)
        
        # 基于OSPF邻居关系补充链接
        ospf_links = self._extract_ospf_neighbors()
        for link in ospf_links:
            router1, router2 = link["node1"]["name"], link["node2"]["name"]
            pair = tuple(sorted([router1, router2]))
            if pair not in processed_pairs:
                links.append(link)
                processed_pairs.add(pair)
        
        return links
    
    def _extract_ospf_neighbors(self) -> List[Dict]:
        """从OSPF配置中提取邻居关系"""
        links = []
        
        for router_name, config_text in self.configs.items():
            neighbors = self._parse_ospf_neighbors(config_text)
            for neighbor_ip in neighbors:
                neighbor_router = self._find_router_by_ip(neighbor_ip)
                if neighbor_router and neighbor_router != router_name:
                    links.append({
                        "node1": {"name": router_name},
                        "node2": {"name": neighbor_router}
                    })
        
        return links
    
    def _parse_ospf_neighbors(self, config_text: str) -> List[str]:
        """解析OSPF邻居IP地址"""
        neighbors = []
        lines = config_text.split('\n')
        in_ospf = False
        
        for line in lines:
            line = line.strip()
            if line.startswith('router ospf'):
                in_ospf = True
            elif in_ospf and line.startswith('network '):
                # OSPF network声明暗示了可能的邻居关系
                # 这里可以根据实际需求扩展
                pass
            elif line == '!' and in_ospf:
                in_ospf = False
                
        return neighbors
    
    @lru_cache(maxsize=64)
    def _find_router_by_ip(self, ip_addr: str) -> str:
        """根据IP地址查找路由器名称"""
        for router_name, interfaces in self.interfaces.items():
            for interface_info in interfaces.values():
                if interface_info.get('ip') == ip_addr:
                    return router_name
        return None
    
    def print_topology_info(self):
        """打印拓扑信息用于调试"""
        print("=== 接口信息 ===")
        for router, interfaces in self.interfaces.items():
            print(f"{router}:")
            for intf_name, intf_info in interfaces.items():
                if 'ip' in intf_info:
                    print(f"  {intf_name}: {intf_info['ip']}/{intf_info.get('mask', 'N/A')} -> {intf_info.get('network', 'N/A')}")
        
        print("\n=== 网络映射 ===")
        for network, routers in self.networks.items():
            if len(routers) > 1:
                print(f"{network}: {routers}")


def main():
    """测试函数"""
    import sys
    
    if len(sys.argv) != 2:
        print("用法: python topology_extractor.py <config_file.json>")
        return 1
    
    config_file = sys.argv[1]
    
    try:
        with open(config_file, 'r') as f:
            config_data = json.load(f)
        
        extractor = TopologyExtractor(config_data)
        topology = extractor.extract_topology()
        
        # 打印调试信息
        extractor.print_topology_info()
        
        # 输出拓扑JSON
        print("\n=== 生成的拓扑 ===")
        print(json.dumps(topology, indent=2, ensure_ascii=False))
        
        return 0
        
    except Exception as e:
        print(f"错误: {e}")
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    exit(main()) 