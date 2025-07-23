
import json
from processor import Processor
from detect_flowConflict import detector_T1

def load_json(filepath):
    """Loads a JSON file."""
    with open(filepath, 'r', encoding='utf-8') as f:
        return json.load(f)

def verify_conflict_pairs_sat_check(intent_pairs, all_intents_data, topology_data):
    """
    Checks specific pairs of intents for conflicts by performing a direct
    satisfiability check using the Processor.
    """
    print("--- Verifying intent conflicts via direct SAT check ---")
    
    # The Processor must be initialized with the full context to correctly map intent IDs to indices.
    processor = Processor(all_intents_data, topology_data, detector_T1(), None)

    for p1, p2 in intent_pairs:
        intent_id_1 = f"intent{p1}"
        intent_id_2 = f"intent{p2}"

        if intent_id_1 not in all_intents_data or intent_id_2 not in all_intents_data:
            print(f"\nSkipping pair ({p1}, {p2}): One or both intents not found.")
            continue

        print(f"\nChecking pair: ({intent_id_1}, {intent_id_2})")
        
        index1 = processor.get_index_from_intent_id(intent_id_1)
        index2 = processor.get_index_from_intent_id(intent_id_2)
        
        # Directly check if the subset of two intents is satisfiable.
        is_sat, _ = processor.check([index1, index2])

        if is_sat:
            print(f"Result: NO CONFLICT between {intent_id_1} and {intent_id_2}")
        else:
            print(f"Result: ==> CONFLICT DETECTED between {intent_id_1} and {intent_id_2}")

if __name__ == "__main__":
    INTENTS_FILE_PATH = 'peaceMaker/input/intents.json'
    TOPOLOGY_FILE_PATH = 'peaceMaker/input/topo.json'

    pairs_to_verify = [
        (5, 10),
        (6, 9),
        (2, 10),
        (2, 7),
        (1, 10),
        (2,6),
        (1,6)

    ]

    try:
        topology = load_json(TOPOLOGY_FILE_PATH)
        intents_file_data = load_json(INTENTS_FILE_PATH)
        all_intents = intents_file_data
             
    except FileNotFoundError as e:
        print(f"Error loading files: {e}")
    except Exception as e:
        print(f"An unexpected error occurred: {e}")
    else:
        verify_conflict_pairs_sat_check(pairs_to_verify, all_intents, topology) 