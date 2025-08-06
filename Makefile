# Makefile for parallel SystemRDL generation
# Usage: make -j8 all

TRM = ug585-zynq-7000-trm.pdf
OUTDIR = build/peripherals
CLI = source .venv/bin/activate && python -m xilinx_rdl.cli.main

# List of all peripherals (extracted from Module Summary in TRM)  
# All 31 unique peripheral types from the complete 52 instances
# Note: Now using correct regfile names that match TOC headings (e.g., FTM not DEBUG_FTM)
PERIPHERALS ?= AXI_HP CAN CORTEXA9_PMU CTI DAP DDRC DEVCFG DMAC ETB \
              FTM FUNNEL GEM GPIO IIC ITM L2CPL310 MPCORE \
              NIC301_ADDR_REGION_CTRL_REGISTERS OCM PL353 PTM QOS301 QSPI \
              SDIO SLCR SPI SWDT TPIU TTC UART USB

# Generate .rdl filenames for each peripheral
RDL_FILES = $(patsubst %,$(OUTDIR)/%.rdl,$(PERIPHERALS))

# Default target
all: $(OUTDIR) $(RDL_FILES) $(OUTDIR)/zynq7000_top.rdl

# Create output directory
$(OUTDIR):
	mkdir -p $(OUTDIR)

# Pattern rule for generating individual peripheral RDL files
$(OUTDIR)/%.rdl: $(TRM) | $(OUTDIR)
	@echo "Generating $@ for peripheral $*..."
	$(CLI) $(TRM) --peripherals $* --modular -o $@ --quiet || \
		(echo "Failed to generate $@" && exit 1)
	@echo "Completed $@"

# Generate top-level RDL that includes all peripherals
$(OUTDIR)/zynq7000_top.rdl: $(RDL_FILES)
	@echo "Generating top-level SystemRDL..."
	source .venv/bin/activate && python generate_top.py $(OUTDIR) > $@
	@echo "Top-level SystemRDL generated: $@"

# Validate the complete SystemRDL  
validate: $(OUTDIR)/zynq7000_top.rdl
	@echo "Validating SystemRDL syntax..."
	@peakrdl dump $< > /dev/null && echo "✓ SystemRDL syntax validation passed!"
	@echo "Running comprehensive register validation..."
	@source .venv/bin/activate && python validate_registers.py $(TRM)

# Clean build artifacts
clean:
	rm -rf $(OUTDIR)

# Performance profiling for individual peripherals
profile-%: $(TRM)
	$(CLI) $(TRM) --peripherals $* --profile --profile-top 10 -o /tmp/test_$*.rdl

# Test comprehensive validation on a small subset
validate-test:
	@echo "Testing comprehensive validation on UART peripheral..."
	@source .venv/bin/activate && python validate_registers.py $(TRM) --peripherals UART -v

.PHONY: all clean validate validate-test