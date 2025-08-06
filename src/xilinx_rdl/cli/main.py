"""Main CLI entry point."""

import argparse
import sys
import logging
from pathlib import Path

from ..parsers.zynq7000 import Zynq7000Parser
from ..core.systemrdl import SystemRDLGenerator

logger = logging.getLogger()

def main():
    """Main CLI function."""
    parser = argparse.ArgumentParser(
        description="Parse Xilinx TRM and generate SystemRDL",
        prog="xilinx-rdl"
    )

    parser.add_argument(
        "-v", "--verbose",
        action="store_true",
        help="Use debug verbosity"
    )
    
    parser.add_argument(
        "trm_path",
        help="Path to the TRM file (PDF)"
    )
    
    parser.add_argument(
        "-o", "--output",
        default="output.rdl", 
        help="Output SystemRDL file path (default: output.rdl)"
    )
    
    parser.add_argument(
        "--soc-type",
        choices=["zynq7000"],
        default="zynq7000",
        help="SoC type (default: zynq7000)"
    )
    
    parser.add_argument(
        "--validate",
        action="store_true",
        help="Validate extraction results"
    )
    
    parser.add_argument(
        "--stats",
        action="store_true", 
        help="Show extraction statistics"
    )
    
    parser.add_argument(
        "--peripherals",
        help="Comma-separated list of peripherals to extract (e.g., ITM,UART,GPIO). If not specified, all peripherals are extracted."
    )
    
    args = parser.parse_args()

    level = logging.INFO
    if args.verbose:
        level = logging.DEBUG
    logging.basicConfig(level=level, format="%(levelname)s: %(message)s")
    
    # Check input file exists
    trm_path = Path(args.trm_path)
    if not trm_path.exists():
        print(f"Error: TRM file not found: {trm_path}")
        sys.exit(1)
    
    try:
        # Create parser based on SoC type
        if args.soc_type == "zynq7000":
            trm_parser = Zynq7000Parser(str(trm_path))
        else:
            print(f"Error: Unsupported SoC type: {args.soc_type}")
            sys.exit(1)
        
        # Parse peripheral filter if provided
        peripheral_filter = None
        if args.peripherals:
            peripheral_filter = [p.strip().upper() for p in args.peripherals.split(',')]
            print(f"Filtering to peripherals: {', '.join(peripheral_filter)}")
        
        # Parse TRM
        print(f"Parsing {args.soc_type} TRM: {trm_path}")
        soc = trm_parser.parse(peripheral_filter=peripheral_filter)
        
        # Show statistics if requested
        if args.stats or args.validate:
            stats = trm_parser.validate_extraction(peripheral_filter=peripheral_filter)
            print(f"\\nExtraction Statistics:")
            print(f"  Register files: {stats['total_regfiles']}")
            print(f"  Peripheral instances: {stats['total_instances']} / {stats['target_instances']} ({stats['instances_coverage']:.1f}%)")
            print(f"  Total registers: {stats['total_registers']} / {stats['target_registers']} ({stats['registers_coverage']:.1f}%)")
        
        # Generate SystemRDL
        print(f"\nGenerating SystemRDL: {args.output}")
        generator = SystemRDLGenerator(soc)
        generator.generate(args.output)
        
        # Validate with PeakRDL if requested
        if args.validate:
            print("\\nValidating SystemRDL with PeakRDL...")
            try:
                import subprocess
                result = subprocess.run(
                    ["peakrdl", "dump", args.output],
                    capture_output=True,
                    text=True,
                    check=True
                )
                print("✓ SystemRDL validation passed")
            except subprocess.CalledProcessError as e:
                print(f"✗ SystemRDL validation failed:")
                print(f"  {e.stderr}")
                sys.exit(1)
            except FileNotFoundError:
                print("  Warning: peakrdl not found, skipping validation")
        
    except Exception as e:
        print(f"Error: {e}")
        sys.exit(1)


def cli():
    """Entry point for setuptools console script."""
    main()


if __name__ == "__main__":
    main()