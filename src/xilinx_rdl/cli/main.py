"""Main CLI entry point."""

import argparse
import sys
import logging
import time
import cProfile
import pstats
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
        "-q", "--quiet",
        action="store_true",
        help="Suppress informational output (only show errors)"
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
    
    parser.add_argument(
        "--modular",
        action="store_true",
        help="Generate modular RDL file (regfile only, no addrmap) for use with includes"
    )
    
    parser.add_argument(
        "--profile",
        action="store_true",
        help="Enable performance profiling and save results to profile.prof"
    )
    
    parser.add_argument(
        "--profile-top",
        type=int,
        default=20,
        help="Number of top functions to show in profile output (default: 20)"
    )
    
    args = parser.parse_args()

    # Configure logging based on verbosity flags
    if args.quiet:
        level = logging.ERROR  # Only show errors
    elif args.verbose:
        level = logging.DEBUG  # Show everything
    else:
        level = logging.INFO   # Normal output
    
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
            if not args.quiet:
                print(f"Filtering to peripherals: {', '.join(peripheral_filter)}")
        
        # Parse TRM with optional profiling
        if not args.quiet:
            print(f"Parsing {args.soc_type} TRM: {trm_path}")
        
        if args.profile:
            # Enable profiling
            profiler = cProfile.Profile()
            start_time = time.time()
            
            profiler.enable()
            soc = trm_parser.parse(peripheral_filter=peripheral_filter)
            profiler.disable()
            
            end_time = time.time()
            total_time = end_time - start_time
            
            # Save profiling results
            profile_file = "profile.prof"
            profiler.dump_stats(profile_file)
            
            # Show profiling summary
            print(f"\n=== Performance Profile ===")
            print(f"Total parsing time: {total_time:.2f} seconds")
            
            stats = pstats.Stats(profile_file)
            stats.sort_stats('cumulative')
            print(f"\nTop {args.profile_top} functions by cumulative time:")
            stats.print_stats(args.profile_top)
            
            print(f"\nProfile data saved to: {profile_file}")
            print(f"Use 'python -m pstats {profile_file}' for interactive analysis")
        else:
            # Normal parsing without profiling
            start_time = time.time()
            soc = trm_parser.parse(peripheral_filter=peripheral_filter)
            end_time = time.time()
            if not args.quiet:
                print(f"Parsing completed in {end_time - start_time:.2f} seconds")
        
        # Show statistics if requested
        if args.stats or args.validate:
            stats = trm_parser.validate_extraction(peripheral_filter=peripheral_filter)
            print(f"\\nExtraction Statistics:")
            print(f"  Register files: {stats['total_regfiles']}")
            print(f"  Peripheral instances: {stats['total_instances']} / {stats['target_instances']} ({stats['instances_coverage']:.1f}%)")
            print(f"  Total registers: {stats['total_registers']} / {stats['target_registers']} ({stats['registers_coverage']:.1f}%)")
        
        # Generate SystemRDL
        if not args.quiet:
            print(f"\nGenerating SystemRDL: {args.output}")
        generator = SystemRDLGenerator(soc)
        generator.generate(args.output, modular=args.modular)
        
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