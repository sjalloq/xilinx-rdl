# Makefile for parallel SystemRDL generation
# Usage: make -j8 all

TRM = ug585-zynq-7000-trm.pdf
OUTDIR = build/peripherals
CLI = source .venv/bin/activate && python -m xilinx_rdl.cli.main

# List of all peripherals (extracted from Module Summary in TRM)
# All 31 unique peripheral types from the complete 52 instances
PERIPHERALS ?= AXI_HP CAN CORTEXA9_PMU CTI DAP DDRC DEBUG_ETB \
              DEBUG_FTM DEBUG_FUNNEL DEBUG_ITM DEBUG_TPIU DEVCFG DMAC GEM \
              GPIO IIC L2CPL310 MPCORE NIC301_ADDR_REGION_CTRL_REGISTERS OCM PL353 \
							PTM QOS301 QSPI SDIO SLCR SPI SWDT TTC UART USB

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
	peakrdl dump $< > /dev/null && echo "Validation passed!"

# Clean build artifacts
clean:
	rm -rf $(OUTDIR)

# Performance profiling for individual peripherals
profile-%: $(TRM)
	$(CLI) $(TRM) --peripherals $* --profile --profile-top 10 -o /tmp/test_$*.rdl

.PHONY: all clean validate