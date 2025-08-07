# xilinx-rdl

Parse Xilinx Technical Reference Manuals (TRMs) and generate SystemRDL register descriptions.

## Overview

This tool automatically extracts register definitions from Xilinx TRM PDFs and generates SystemRDL files that can be used for:
- Hardware verification and validation
- Driver development
- Register documentation
- Hardware/software interface specifications

Currently supports:
- **Zynq-7000 SoC** (ug585-zynq-7000-trm.pdf)

## Features

- **PDF Parsing**: Extracts register definitions directly from Xilinx TRM PDFs
- **Parallel Processing**: Build multiple peripherals simultaneously
- **Validation**: Comprehensive validation against expected register counts
- **Caching**: Fast incremental builds with intelligent caching
- **Modular Output**: Generates separate RDL files per peripheral
- **Statistics**: Detailed reporting on parsing coverage

## Quick Start

### Prerequisites

- Python 3.9+
- Internet connection (for automatic TRM download)

### Installation

```bash
# Clone the repository
git clone https://github.com/sjalloq/xilinx-rdl.git
cd xilinx-rdl

# Set up development environment
source sourceme
```

### Basic Usage

```bash
# Generate SystemRDL for all peripherals (automatically downloads TRM)
make -j8 all

# Or download TRM manually first
make download-trm

# Generate RDL for specific peripheral
xilinx-rdl ug585-zynq-7000-trm.pdf --peripherals UART -o uart.rdl

# Validate generated files
make validate

# View statistics
xilinx-rdl ug585-zynq-7000-trm.pdf --stats
```

## Project Structure

```
xilinx-rdl/
├── src/xilinx_rdl/
│   ├── core/           # Core data models and SystemRDL generation
│   ├── parsers/        # TRM PDF parsers
│   ├── validation/     # Register validation tools
│   ├── cli/            # Command-line interface
│   └── tools/          # Helper tools
├── build/peripherals/  # Generated RDL files (after make all)
├── Makefile            # Parallel build system with auto-download
└── ug585-zynq-7000-trm.pdf  # TRM PDF (auto-downloaded)
```

## Generated Output

The tool generates:
- Individual RDL files for each peripheral (e.g., `UART.rdl`, `GEM.rdl`)
- A top-level `zynq7000_top.rdl` that includes all peripherals
- Complete register maps with:
  - Register offsets and addresses
  - Bit field definitions
  - Access types (RW, RO, WO, etc.)
  - Reset values
  - Descriptions from TRM

### Example Output

```systemrdl
regfile UART {
    name = "UART";
    desc = "UART Controller (UART)";

    reg {
        name = "CR";
        desc = "UART Control Register";
        field {
            name = "RXRST";
            sw = rw;
            hw = r;
            reset = 0x0;
        } RXRST[0:0];
        // ... more fields
    } CR @ 0x0;

    // ... more registers
}

addrmap zynq7000 {
    UART uart0 @ 0xE0000000;
    UART uart1 @ 0xE0001000;
    // ... other peripherals
}
```

## Command-Line Interface

### Parse TRM and Generate RDL

```bash
xilinx-rdl <trm_pdf> [options]

Options:
  -o, --output PATH          Output RDL file
  --peripherals LIST         Comma-separated list of peripherals
  --modular                  Generate modular RDL (regfile definitions)
  --validate                 Validate against expected counts
  --stats                    Show parsing statistics
  --profile                  Enable performance profiling
  -v, --verbose             Verbose output
  -q, --quiet               Suppress output
```

### Validate Generated RDL

```bash
xilinx-rdl-validate <trm_pdf> [options]

Options:
  --rdl-dir PATH            Directory with RDL files to validate
  --peripherals LIST        Specific peripherals to validate
  --no-cache               Disable caching
  -o, --output PATH        Save report to file
```

## Development

See [CONTRIBUTING.md](CONTRIBUTING.md) for development setup and guidelines.

### Quick Development Setup

```bash
source sourceme  # Sets up venv, installs deps, configures pre-commit
make -j8 all     # Build all RDL files
make validate    # Validate output
lint            # Run linters (alias from sourceme)
test            # Run tests (alias from sourceme)
```

## Performance

On a modern multi-core system:
- Full parse and RDL generation: ~2-3 minutes
- Validation (with cache): ~7 seconds
- Individual peripheral: ~5-10 seconds

The tool processes:
- 31 peripheral types
- 1,264 registers
- 52 peripheral instances

## Architecture

The parser uses a multi-stage approach:

1. **TOC Analysis**: Builds page index from PDF table of contents
2. **Module Discovery**: Extracts peripheral instances from Module Summary
3. **Register Extraction**: Parses register definitions from Appendix A
4. **Field Parsing**: Extracts bit fields from register tables
5. **RDL Generation**: Creates SystemRDL with proper hierarchy

Key features:
- **Modular Parsers**: Extensible to other Xilinx SoCs
- **Intelligent Caching**: Caches parsed data for fast rebuilds
- **Parallel Processing**: Build multiple peripherals simultaneously
- **Comprehensive Validation**: Ensures all expected registers are captured

## Known Limitations

- Some complex table layouts may require manual review
- Registers with missing field names need special handling
- Multi-page tables require careful boundary detection

## Future Work

- Support for additional Xilinx SoCs (Zynq UltraScale+, Versal)
- Export to other formats (IP-XACT, C headers, documentation)
- Integration with hardware design tools
- Register access sequence validation

## License

MIT License - See [LICENSE](LICENSE) file for details.

## Acknowledgments

- Uses [PeakRDL](https://github.com/SystemRDL/PeakRDL) for SystemRDL processing
- Built with [PyMuPDF](https://github.com/pymupdf/PyMuPDF) for PDF parsing

## Support

For issues, questions, or contributions, please visit:
https://github.com/sjalloq/xilinx-rdl
