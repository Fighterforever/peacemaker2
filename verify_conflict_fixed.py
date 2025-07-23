import json
import os
from processor import Processor
from detect_flowConflict import detector_T1
from detect_networkConflict import detector_T2

def main():
    current_dir = os.path.dirname(os.path.abspath(__file__))
    topology_path = os.path.join(current_dir, 'input/topo.json')
    intents_path = os.path.join(current_dir, 'input/intents.json')

    print("--- Loading Data ---")
    with open(topology_path, 'r') as f:
        topology = json.load(f)
        print("  - Topology loaded.")

    with open(intents_path, 'r') as f:
        all_intents_nested = json.load(f)
        all_intents_data = {}
        if 'priority1' in all_intents_nested:
            all_intents_data.update(all_intents_nested.get('priority1', {}))
        if 'priority2' in all_intents_nested:
            all_intents_data.update(all_intents_nested.get('priority2', {}))
        print(f"  - {len(all_intents_data)} total intents loaded.")

    target_intent_ids = [
        'intent3', 'intent4', 'intent5', 'intent6', 'intent7', 'intent8',
        'intent9', 'intent10', 'intent11', 'intent12', 'intent13', 'intent14',
        'intent15', 'intent16', 'intent17', 'intent18', 'intent19', 'intent20'
    ]
    print(f"\n--- Verifying a specific set of {len(target_intent_ids)} intents ---")
    for i in range(0, len(target_intent_ids), 6):
        print(f"  {target_intent_ids[i:i+6]}")

    print("\n--- Initializing Conflict Detectors ---")
    detectorT1 = detector_T1()
    detectorT2 = detector_T2()
    
    processor = Processor(all_intents_data, topology, detectorT1, detectorT2)
    print("  - Processor initialized.")

    try:
        target_indices = [processor.id_to_index[intent_id] for intent_id in target_intent_ids]
    except KeyError as e:
        print(f"错误：意图 ID '{e}' 在加载的意图数据中未找到。")
        return

    print("\n--- Running Conflict Check ---")
    is_sat, payload = processor.check(target_indices)

    print("\n" + "="*30)
    print("        VERIFICATION RESULT")
    print("="*30)
    print(f"  - is_sat: {is_sat}")

    if not is_sat:
        print("  - Conclusion: CONFLICT DETECTED.")
        print("  - This matches the log output ('is_sat False').")
        if payload:
            print(f"  - Solver Payload: {payload}")
    else:
        print("  - Conclusion: NO CONFLICT DETECTED.")
        print("  - This CONTRADICTS the log output ('is_sat False').")
    print("="*30)

if __name__ == "__main__":
    main()
