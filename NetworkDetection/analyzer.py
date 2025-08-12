#!/usr/bin/env python3
"""
运行方式：python analyzer.py R1 config.json --operations R3,R1 R2,R3 注意用空格分割不同边操作，可以加最后加--debug
"""

import sys
import argparse
from typing import List, Tuple
from .network_analyzer import detector_T2


def parse_operations(operations_str: str) -> List[Tuple[str, str]]:
    if not operations_str:
        return []
    
    operations = []
    for op in operations_str.split():
        if ',' in op:
            from_router, to_router = op.split(',', 1)
            operations.append((from_router.strip(), to_router.strip()))
    
    return operations


def main():
    parser = argparse.ArgumentParser(
        description="Loop Detection",
        epilog="Example: python analyzer.py R1 config.json --operations R3,R1"
    )
    
    parser.add_argument("destination", help="Target destination router (e.g., R1)")
    parser.add_argument("config_file", help="JSON configuration file path")
    parser.add_argument("--operations", 
                       help="Static route operations: R3,R1 R2,R3 (space separated)")
    parser.add_argument("--debug", action="store_true", 
                       help="Enable debug output")
    
    args = parser.parse_args()
    
    operations = parse_operations(args.operations or "")
    
    try:
        analyzer = detector_T2(args.config_file, debug=args.debug)
        
        if args.destination not in analyzer.routers:
            print(f"   Destination '{args.destination}' not found")
            print(f"   Available routers: {', '.join(analyzer.routers)}")
            return 1
        
        analyzer.run_analysis(args.destination, operations)
        return 0
        
    except FileNotFoundError:
        print(f"   Configuration file not found: {args.config_file}")
        return 1
    except Exception as e:
        print(f"   Analysis failed: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main()) 