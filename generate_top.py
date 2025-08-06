#!/usr/bin/env python3
"""Generate top-level SystemRDL file with includes for all peripherals."""

import sys
import re
from pathlib import Path

def extract_regfile_name(rdl_file):
    """Extract the regfile name from an RDL file."""
    content = rdl_file.read_text()
    match = re.search(r'regfile\s+(\w+)\s*{', content)
    if match:
        return match.group(1)
    return None

def extract_instances(rdl_file):
    """Extract peripheral instances from comments in modular RDL files."""
    content = rdl_file.read_text()
    instances = []
    
    # Look for instance information in comments (modular format)
    # Format: // REGFILE_NAME INSTANCE_NAME @ 0xADDRESS;
    instance_pattern = r'^//\s+(\w+)\s+(\w+)\s*@\s*(0x[0-9A-Fa-f]+);'
    for match in re.finditer(instance_pattern, content, re.MULTILINE):
        regfile_name, instance_name, address = match.groups()
        instances.append({
            'regfile': regfile_name,
            'instance': instance_name,
            'address': address
        })
    
    # If no instances found in comments, try to find addrmap (non-modular files)
    if not instances:
        addrmap_match = re.search(r'addrmap\s+\w+\s*{.*?};', content, re.DOTALL)
        if addrmap_match:
            addrmap_content = addrmap_match.group(0)
            # Find all instance declarations
            instance_pattern = r'(\w+)\s+(\w+)\s*@\s*(0x[0-9A-Fa-f]+);'
            for match in re.finditer(instance_pattern, addrmap_content):
                regfile_name, instance_name, address = match.groups()
                instances.append({
                    'regfile': regfile_name,
                    'instance': instance_name,
                    'address': address
                })
    
    return instances

def generate_top_level(peripheral_dir):
    """Generate top-level SystemRDL with includes."""
    peripheral_dir = Path(peripheral_dir)
    rdl_files = sorted(peripheral_dir.glob("*.rdl"))
    
    # Filter out any existing top-level file
    rdl_files = [f for f in rdl_files if 'top' not in f.name.lower()]
    
    if not rdl_files:
        print("Error: No RDL files found in", peripheral_dir, file=sys.stderr)
        sys.exit(1)
    
    # Generate the top-level RDL
    print("// Generated top-level SystemRDL for Zynq-7000")
    print("// This file includes all peripheral register definitions")
    print()
    
    # Add includes for each peripheral
    print("// Peripheral register definitions")
    for rdl_file in rdl_files:
        relative_path = rdl_file.name
        print(f'`include "{relative_path}"')
    
    print()
    print("// Top-level address map")
    print("addrmap zynq_7000 {")
    print('    name = "Zynq-7000";')
    print('    desc = "Xilinx Zynq-7000 All Programmable SoC";')
    print()
    
    # Collect all instances from all RDL files
    all_instances = []
    for rdl_file in rdl_files:
        instances = extract_instances(rdl_file)
        all_instances.extend(instances)
    
    # Group instances by regfile type for better organization
    instances_by_regfile = {}
    for inst in all_instances:
        regfile = inst['regfile']
        if regfile not in instances_by_regfile:
            instances_by_regfile[regfile] = []
        instances_by_regfile[regfile].append(inst)
    
    # Generate instance declarations
    print("    // Peripheral instances")
    for regfile in sorted(instances_by_regfile.keys()):
        instances = instances_by_regfile[regfile]
        if len(instances) == 1:
            inst = instances[0]
            print(f"    {inst['regfile']} {inst['instance']} @ {inst['address']};")
        else:
            print(f"    // {regfile} instances")
            for inst in sorted(instances, key=lambda x: x['instance']):
                print(f"    {inst['regfile']} {inst['instance']} @ {inst['address']};")
        print()
    
    print("};")

if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage: python generate_top.py <peripheral_dir>", file=sys.stderr)
        sys.exit(1)
    
    generate_top_level(sys.argv[1])