#!/usr/bin/env python3
"""Validate generated RDL files against PDF expectations."""

import argparse
import logging
import sys
import re
from pathlib import Path
from typing import Dict, List, Set

from ..validation.register_validator import RegisterValidator, PeripheralValidation, ExpectedRegister

def parse_rdl_file(rdl_path: Path) -> Set[str]:
    """Parse an RDL file to extract register names."""
    registers = set()
    
    with open(rdl_path, 'r') as f:
        content = f.read()
        
        # Find all register definitions
        # Looking for: reg { name = "REGISTER_NAME"; ... } at offset
        # Split by "reg {" to find each register block
        reg_blocks = content.split('reg {')[1:]  # Skip the first split before any reg
        
        for block in reg_blocks:
            # Find the register name in this block
            # Look for the first name = "..." that appears
            name_match = re.search(r'^\s*name\s*=\s*"([^"]+)"', block, re.MULTILINE)
            if name_match:
                registers.add(name_match.group(1))
    
    return registers

def validate_rdl_files(trm_path: str, rdl_dir: Path, peripheral_filter=None) -> Dict[str, PeripheralValidation]:
    """Validate generated RDL files against PDF expectations."""
    
    # Get expected registers from PDF (uses cache if available)
    validator = RegisterValidator(trm_path)
    expected_registers = validator._extract_expected_registers()
    
    # Filter if requested
    if peripheral_filter:
        filtered = {}
        for p in peripheral_filter:
            if p in expected_registers:
                filtered[p] = expected_registers[p]
        expected_registers = filtered
    
    validation_results = {}
    
    for peripheral_type, expected_regs in expected_registers.items():
        rdl_file = rdl_dir / f"{peripheral_type}.rdl"
        
        if not rdl_file.exists():
            # No RDL file generated for this peripheral
            validation_results[peripheral_type] = PeripheralValidation(
                peripheral_type=peripheral_type,
                expected_count=len(expected_regs),
                actual_count=0,
                expected_registers=expected_regs,
                missing_registers=[reg.name for reg in expected_regs],
                coverage=0.0
            )
            continue
        
        # Parse the RDL file to get actual registers
        actual_reg_names = parse_rdl_file(rdl_file)
        
        # Compare expected vs actual
        expected_names = {reg.name for reg in expected_regs}
        
        # For matching, we need to handle the software name mapping
        # The RDL uses software names, but expected has the full names
        # We'll need to be more flexible in matching
        matched = set()
        for expected_reg in expected_regs:
            # Check if any actual register matches (could be software name)
            for actual in actual_reg_names:
                if actual in expected_reg.name or expected_reg.name.endswith(actual):
                    matched.add(expected_reg.name)
                    break
        
        missing_names = list(expected_names - matched)
        coverage = len(matched) / len(expected_regs) * 100 if expected_regs else 0
        
        validation_results[peripheral_type] = PeripheralValidation(
            peripheral_type=peripheral_type,
            expected_count=len(expected_regs),
            actual_count=len(actual_reg_names),
            expected_registers=expected_regs,
            missing_registers=missing_names,
            coverage=coverage
        )
    
    return validation_results

def main():
    parser = argparse.ArgumentParser(description="Validate generated RDL files against PDF expectations")
    parser.add_argument("trm_path", help="Path to TRM PDF file (for expected register list)")
    parser.add_argument("--rdl-dir", default="build/peripherals", help="Directory containing generated RDL files")
    parser.add_argument("-v", "--verbose", action="store_true", help="Enable verbose logging")
    parser.add_argument("-o", "--output", help="Output report file (default: print to stdout)")
    parser.add_argument("--peripherals", help="Comma-separated list of peripherals to validate (default: all)")
    parser.add_argument("--no-cache", action="store_true", help="Disable caching of expected registers")
    
    args = parser.parse_args()
    
    # Configure logging
    level = logging.DEBUG if args.verbose else logging.INFO
    logging.basicConfig(level=level, format="%(levelname)s: %(message)s")
    
    try:
        print("Validating generated RDL files...")
        
        peripheral_filter = None
        if args.peripherals:
            peripheral_filter = [p.strip().upper() for p in args.peripherals.split(',')]
            print(f"Filtering to peripherals: {', '.join(peripheral_filter)}")
        
        rdl_dir = Path(args.rdl_dir)
        if not rdl_dir.exists():
            print(f"Error: RDL directory does not exist: {rdl_dir}")
            print("Run 'make all' first to generate RDL files")
            return 1
        
        # Create validator (will use cache for expected registers)
        validator = RegisterValidator(args.trm_path, use_cache=not args.no_cache)
        
        # Validate RDL files
        validation_results = validate_rdl_files(args.trm_path, rdl_dir, peripheral_filter)
        
        # Generate report
        report = validator.generate_validation_report(validation_results)
        
        # Output report
        if args.output:
            with open(args.output, 'w') as f:
                f.write(report)
            print(f"Validation report written to: {args.output}")
        else:
            print("\n" + report)
        
        # Summary
        total_expected = sum(result.expected_count for result in validation_results.values())
        total_actual = sum(result.actual_count for result in validation_results.values())
        overall_coverage = sum(len(result.expected_registers) - len(result.missing_registers) 
                              for result in validation_results.values()) / total_expected * 100 if total_expected > 0 else 0
        
        print(f"\nValidation Summary:")
        print(f"  Overall coverage: {overall_coverage:.1f}% registers matched")
        print(f"  Total expected: {total_expected} registers")
        print(f"  Total in RDL files: {total_actual} registers")
        
        if overall_coverage < 100:
            total_missing = sum(len(result.missing_registers) for result in validation_results.values())
            print(f"  Missing {total_missing} register matches - see report for details")
            return 1
        else:
            print("  ✓ All expected registers found!")
            return 0
        
    except Exception as e:
        print(f"Error: {e}")
        if args.verbose:
            import traceback
            traceback.print_exc()
        return 1

if __name__ == "__main__":
    sys.exit(main())