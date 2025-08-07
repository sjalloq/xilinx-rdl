# Makefile for parallel SystemRDL generation
# Usage: make -j8 all

TRM = ug585-zynq-7000-trm.pdf
TRM_URL = https://docs.amd.com/v/u/en-US/ug585-zynq-7000-trm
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
all: $(TRM) $(OUTDIR) $(RDL_FILES) $(OUTDIR)/zynq7000_top.rdl

# Download TRM PDF if not present
$(TRM):
	@echo "Downloading Zynq-7000 TRM..."
	@if command -v wget >/dev/null 2>&1; then \
		wget "$(TRM_URL)" -O "$(TRM)" --progress=bar:force; \
	elif command -v curl >/dev/null 2>&1; then \
		curl -L "$(TRM_URL)" -o "$(TRM)" --progress-bar; \
	else \
		echo "Error: Neither wget nor curl found. Please install one of them or manually download:"; \
		echo "$(TRM_URL)"; \
		exit 1; \
	fi
	@echo "TRM downloaded successfully: $(TRM)"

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
	source .venv/bin/activate && python -m xilinx_rdl.tools.generate_top $(OUTDIR) > $@
	@echo "Top-level SystemRDL generated: $@"

# Validate the complete SystemRDL  
validate: $(OUTDIR)/zynq7000_top.rdl
	@echo "Validating SystemRDL syntax..."
	@peakrdl dump $< > /dev/null && echo "✓ SystemRDL syntax validation passed!"
	@echo "Validating generated RDL against PDF expectations..."
	@source .venv/bin/activate && xilinx-rdl-validate $(TRM) --rdl-dir $(OUTDIR)

# Clean build artifacts
clean:
	rm -rf $(OUTDIR)
	rm -f *.log *.rdl

# Clean everything including downloaded TRM
clean-all: clean
	rm -f $(TRM)

# Download TRM only
download-trm: $(TRM)

# Performance profiling for individual peripherals
profile-%: $(TRM)
	$(CLI) $(TRM) --peripherals $* --profile --profile-top 10 -o /tmp/test_$*.rdl

.PHONY: all clean clean-all download-trm validate validate-test