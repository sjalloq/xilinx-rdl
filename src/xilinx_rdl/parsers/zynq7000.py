"""Zynq-7000 TRM parser implementation."""

import re
from typing import List, Dict, Any, Optional, Tuple
import pymupdf as fitz
import logging

from .base import BaseTRMParser, TRMParserError
from ..core.models import SoC, RegisterFile, Register, BitField, PeripheralInstance

logger = logging.getLogger()

class Zynq7000Parser(BaseTRMParser):
    """Parser for Zynq-7000 Technical Reference Manual (PDF format)."""
    
    def __init__(self, trm_path: str):
        super().__init__(trm_path)
        self.doc = fitz.open(str(self.trm_path))
        
        # Page locations (0-indexed for PyMuPDF)
        self.module_summary_page = 830  # Module Summary table location
        self.appendix_a_start = 832    # Start of Appendix A register definitions
        self.appendix_a_end = 1929      # End of Appendix A 
        
        # Cache for expensive operations
        self._page_tables_cache = {}  # Cache find_tables() results
        self._page_text_cache = {}    # Cache get_text() results
        self._page_blocks_cache = {}  # Cache get_text("blocks") results
        
        # Compile regex patterns for table detection
        self._compile_patterns()
    
    def _compile_patterns(self) -> None:
        """Compile regex patterns for efficient table detection."""
        # Register table header patterns
        self.table_header_patterns = [
            re.compile(r'Bit\s+.*Field\s+Name\s+.*Access\s+.*Reset\s+.*Description', re.IGNORECASE),
            re.compile(r'Bits\s+.*Name\s+.*Access\s+.*Reset\s+.*Description', re.IGNORECASE),
            re.compile(r'Bits\s+.*Field\s+.*Type\s+.*Reset\s+.*Description', re.IGNORECASE),
            re.compile(r'Register\s+Name\s+.*Offset\s+.*Access\s+.*Description', re.IGNORECASE),
            re.compile(r'Offset\s+.*Register\s+Name\s+.*Description', re.IGNORECASE)
        ]
        
        # Bit range patterns
        self.bit_range_pattern = re.compile(r'(\d+)(?:[:]\s*(\d+))?')
        self.offset_pattern = re.compile(r'0x[0-9A-Fa-f]{4,8}')
    
    def _get_page_tables(self, page_num: int):
        """Get tables for a page (cached)."""
        if page_num not in self._page_tables_cache:
            page = self.doc[page_num-1]
            self._page_tables_cache[page_num] = list(page.find_tables())
        return self._page_tables_cache[page_num]
    
    def _get_page_text(self, page_num: int, sort: bool = True):
        """Get text for a page (cached)."""
        cache_key = (page_num, sort)
        if cache_key not in self._page_text_cache:
            page = self.doc[page_num-1]
            self._page_text_cache[cache_key] = page.get_text(sort=sort)
        return self._page_text_cache[cache_key]
    
    def _get_page_blocks(self, page_num: int, sort: bool = True):
        """Get text blocks for a page (cached)."""
        cache_key = (page_num, sort)
        if cache_key not in self._page_blocks_cache:
            page = self.doc[page_num-1]
            self._page_blocks_cache[cache_key] = page.get_text("blocks", sort=sort)
        return self._page_blocks_cache[cache_key]
    
    def parse(self, peripheral_filter: Optional[List[str]] = None) -> SoC:
        """Parse the complete Zynq-7000 TRM and return SoC model.
        
        Args:
            peripheral_filter: Optional list of peripheral types to extract (e.g., ['ITM', 'UART'])
        """
        logger.info("Parsing Zynq-7000 TRM...")
        
        # Create SoC model
        soc = SoC(
            name="Zynq-7000",
            description="Xilinx Zynq-7000 All Programmable SoC"
        )
        
        # Step 1: Extract module summary to get all peripheral instances
        modules = self.extract_module_summary()
        logger.debug(f"Found {len(modules)} peripheral instances in Module Summary")
        
        # for module in modules:
        #     for k,v in module.items():
        #         print(f"{k}:{v}") 
        #     print("")

        # Step 2: Group modules by peripheral type to create regfiles
        regfile_groups = self._group_modules_by_type(modules)
        
        # Apply peripheral filter if provided
        if peripheral_filter:
            filtered_groups = {}
            for peripheral_type, instances in regfile_groups.items():
                # Check if any filter matches this peripheral type (exact match only)
                for filter_name in peripheral_filter:
                    if filter_name == peripheral_type.upper():
                        filtered_groups[peripheral_type] = instances
                        break
            regfile_groups = filtered_groups
            logger.debug(f"Filtered to {len(regfile_groups)} peripheral types: {', '.join(regfile_groups.keys())}")
        
        # Step 2.5: Build page index for all peripherals in one pass
        logger.debug("\nBuilding page index for all peripherals...")
        page_index = self._build_peripheral_page_index(modules)
        logger.debug(f"Page index built: {sum(len(pages) for pages in page_index.values())} total page references")
        
        # Step 3: Extract register definitions for each peripheral type
        for peripheral_type, instances in regfile_groups.items():
            logger.info(f"Extracting registers for {peripheral_type}...")
            
            # Create regfile for this peripheral type
            regfile = RegisterFile(
                name=peripheral_type.upper(),
                description=f"{peripheral_type} register definitions"
            )
            
            # Extract registers (use first instance to get register structure)
            # Pass the pre-built page index for efficiency
            registers = self._extract_generic_registers(peripheral_type, instances[0], page_index)
            
            if registers:
                for register in registers:
                    regfile.add_register(register)
                
                # Add regfile to SoC
                soc.add_regfile(regfile)
                logger.debug(f"  Added regfile '{regfile.name}' with {len(registers)} registers")
                
                # Add all instances for this peripheral type
                for instance_info in instances:
                    # Validate and parse base address
                    addr_str = instance_info['starting_address']
                    try:
                        if addr_str.startswith('0x'):
                            base_address = int(addr_str, 16)
                        else:
                            logger.warning(f"    Warning: Invalid address format '{addr_str}' for {instance_info['instance_name']}, skipping")
                            continue
                    except ValueError:
                        logger.warning(f"    Warning: Could not parse address '{addr_str}' for {instance_info['instance_name']}, skipping")
                        continue
                    
                    instance = PeripheralInstance(
                        instance_name=instance_info['instance_name'],
                        regfile_name=regfile.name,
                        base_address=base_address,
                        description=instance_info['description']
                    )
                    soc.add_instance(instance)
            else:
                logger.error(f"  No registers found for {peripheral_type}")
                exit(1)
        
        return soc
    
    def extract_module_summary(self) -> List[Dict[str, Any]]:
        """Extract the Module Summary table to get all peripheral instances."""
        logger.debug(f"Extracting Module Summary from page {self.module_summary_page}...")
        
        modules = []
        
        # Module Summary spans multiple pages, search around the target page
        for search_page in range(self.module_summary_page - 2, self.module_summary_page + 5):
            if search_page < 0 or search_page >= len(self.doc):
                continue
            
            tables = self._get_page_tables(search_page)
            
            for table in tables:
                table_data = table.extract()
                
                # Look for Module Summary table format
                if (table_data and len(table_data[0]) >= 3 and 
                    ('Module Name' in str(table_data[0])) and 
                    ('Module Type' in str(table_data[0]))):
                    
                    logger.debug(f"  Found Module Summary table on page {search_page} with {len(table_data)} rows")
                    
                    # Extract module rows (skip header and footer)
                    for row in table_data[1:]:
                        if (row[0] and row[0].strip() and 
                            not row[0].strip().startswith('50') and  # Skip footer
                            not row[0].strip().startswith('Total') and
                            len(row[0].strip()) > 2):  # Valid module name
                            
                            # Handle different table formats - the actual format appears to be:
                            # Name, Type, Address, Description
                            if len(row) >= 4:  # Full format: Name, Type, Address, Description
                                module_name = ' '.join(row[0].replace('\n', ' ').strip().split())
                                module_type = row[1].replace('\n', ' ').strip()
                                starting_address = row[2].strip()  # Address is in column 2
                                description = row[3].replace('\n', ' ').strip()
                                register_count = 'Unknown'
                            elif len(row) >= 3:  # Simplified format: Name, Type, Address
                                module_name = ' '.join(row[0].replace('\n', ' ').strip().split())
                                module_type = row[1].replace('\n', ' ').strip()
                                starting_address = row[2].strip()
                                description = f"{module_name} - {module_type}"
                                register_count = 'Unknown'
                            else:
                                continue  # Skip invalid rows
                            
                            # Generate instance name and peripheral type
                            instance_name, peripheral_type = self._parse_module_names(module_name, module_type)
                            
                            module = {
                                'name': module_name,
                                'instance_name': instance_name,
                                'peripheral_type': peripheral_type,
                                'type': module_type,
                                'register_count': register_count,
                                'starting_address': starting_address,
                                'description': description
                            }
                            
                            # Avoid duplicates across pages
                            if not any(m['name'] == module['name'] for m in modules):
                                modules.append(module)
        
        logger.debug(f"Total modules extracted: {len(modules)}")
        return modules
    
    def _parse_module_names(self, module_name: str, module_type: str) -> Tuple[str, str]:
        """Parse module name and type to extract instance name and peripheral type.
        
        Args:
            module_name: Raw module name from PDF (e.g., "debug_cpu_ct i0", "uart0")  
            module_type: Raw module type from PDF (e.g., "cti", "uart")
            
        Returns:
            Tuple of (instance_name, peripheral_type) where:
            - instance_name: Clean instance name (e.g., "DEBUG_CPU_CTI0", "UART0")
            - peripheral_type: Regfile name matching TOC heading (e.g., "CTI", "UART")
        """
        # Clean and normalize both inputs
        clean_module_name = ' '.join(module_name.split())  # normalize whitespace
        clean_module_type = module_type.strip().upper().replace(' ', '')
        clean_instance = clean_module_name.upper().replace(' ', '')
        
        # Peripheral type should be derived from module_type (matches TOC headings)
        if clean_module_type:
            peripheral_type = clean_module_type
        else:
            # Fallback: derive from module name (shouldn't happen with good PDF data)
            match = re.match(r'^([a-zA-Z_]+?)(\d*)$', clean_instance.lower())
            if match:
                peripheral_type = match.group(1).upper()
            else:
                peripheral_type = clean_instance
        
        return clean_instance, peripheral_type
    
    def _group_modules_by_type(self, modules: List[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
        """Group modules by peripheral type."""
        groups = {}
        
        for module in modules:
            peripheral_type = module['peripheral_type']
            if peripheral_type not in groups:
                groups[peripheral_type] = []
            groups[peripheral_type].append(module)
        
        return groups
    
    def _build_peripheral_page_index(self, modules: List[Dict[str, Any]]) -> Dict[str, List[int]]:
        """Build an index mapping peripheral types to their page ranges using PDF TOC."""
        page_index = {}
        
        # Extract unique module types from modules (these map to TOC sections)
        module_types = set()
        peripheral_to_module_type = {}
        
        for module in modules:
            peripheral_type = module.get('peripheral_type', '')
            module_type = module.get('type', '')
            
            if peripheral_type and module_type:
                # Clean up module type - remove extra spaces and normalize
                clean_module_type = ' '.join(module_type.split()).upper().replace(' ', '')
                module_types.add(clean_module_type)
                peripheral_to_module_type[peripheral_type.upper()] = clean_module_type
        
        logger.debug(f"  Looking for {len(module_types)} module types from Module Summary:")
        for peripheral, module_type in sorted(peripheral_to_module_type.items()):
            logger.debug(f"    {peripheral} → {module_type}")
        
        # Get PDF table of contents
        toc = self.doc.get_toc()
        if not toc:
            logger.error("No TOC found")
            exit(1)
        
        # Extract peripheral sections from TOC using module types
        # Look for entries like "Register (module_type) REGISTER_NAME"
        peripheral_sections = {}

        in_appendix_a = False
        prev_module_type = None
        section_pages = dict()
        for level, title, page in toc:

            if not in_appendix_a:
                if "Appx. A" in title:
                    in_appendix_a = True
                    continue
                else:
                    continue  # Skip until we get to the Appendix A section
            else:
                if "Appx. B" in title:
                    in_appendix_a = False
                    section_pages[prev_module_type]["end"] = page
                    break

            # First 3 titles of Appendix A are not peripheral blocks.
            if title in ["Overview", "Acronyms", "Module Summary"]:
                continue

            if level == 3:
                # Look for a title that matches `CAN Controller `
                if match := re.search(r".+\s\(([A-za-z0-9_]+)\)$", title):
                    
                    # Uppercase the module type
                    module_type = match.group(1).upper()
                    
                    # Update the end of the previous section when we find a new one.
                    if prev_module_type is not None:
                        section_pages[prev_module_type]["end"] = page

                    # Update 'previous' value and create a new dict entry.
                    prev_module_type = module_type
                    section_pages[module_type] = {"start": page, "end": None}
                else:
                    logger.error(f"    ERROR: not match on {title}")
                    exit(1)

        # 
        module_types_from_toc = section_pages.keys()

        # Find all peripherals that use this module type
        for peripheral_type, module_type in peripheral_to_module_type.items():
            module_type_clean = module_type # REVISIT: remove
            if module_type_clean in module_types_from_toc:
                if peripheral_type not in peripheral_sections:
                    peripheral_sections[peripheral_type] = []

                start = section_pages[module_type]["start"]
                end = section_pages[module_type]["end"]
                logger.debug(f"    Module {module_type_clean}:  start={start} end={end}")
                for page in range(start,end+1):
                    peripheral_sections[peripheral_type].append(page)

        # Build page ranges for each peripheral
        for peripheral_type in peripheral_to_module_type.keys():
            if peripheral_type in peripheral_sections:
                pages = sorted(set(peripheral_sections[peripheral_type]))
                page_index[peripheral_type.lower()] = pages
                logger.debug(f"    {peripheral_type}: {len(pages)} pages from TOC ({pages[0]}-{pages[-1]})")
            else:
                logger.debug(f"    {peripheral_type}: Not found in TOC")
                page_index[peripheral_type.lower()] = []
        
        total_pages = sum(len(pages) for pages in page_index.values())
        logger.debug(f"  Built page index from TOC: {total_pages} total page references")
        
        return page_index
    
    
    def _extract_generic_registers(self, peripheral_type: str, instance_info: Dict[str, Any], page_index: Dict[str, List[int]]) -> List[Register]:
        """Generic register extractor that works across all pages for a peripheral type."""
        logger.debug(f"  Using generic extractor for {peripheral_type}...")
        
        registers = []
        peripheral_name = instance_info.get('name', '').lower()
        raw_module_type = instance_info.get('type', '')
        # Clean module type - remove extra spaces from PDF text wrapping  
        module_type = raw_module_type.replace(' ', '').upper() if raw_module_type else ''

        logger.debug(f"    peripheral_name: {peripheral_name}, type: {peripheral_type}, module_type: {module_type}")
        
        # Use the pre-built page index to find relevant pages
        found_pages = set()
        
        # Look up pages from index using various search terms
        search_terms = [
            peripheral_name,
            peripheral_type.lower(),
            module_type.lower()
        ]
        
        for term in search_terms:
            if term and term in page_index:
                found_pages.update(page_index[term])
        
        # Convert to sorted list
        found_pages = sorted(list(found_pages))

        if found_pages:
            logger.debug(f"    Found potential {peripheral_type} content on pages: {found_pages}") 
        
        # Extract registers using multi-page approach with correct module type
        registers = self._extract_registers_from_multiple_pages(found_pages, module_type)
        
        return registers
    
    def _extract_registers_from_multiple_pages(self, page_numbers: List[int], peripheral_type: str) -> List[Register]:
        """Extract registers using two-stage approach: discovery then processing."""
        registers = []
        
        try:
            # Stage 1: Discover all register headings
            register_headings = self._discover_register_headings(page_numbers, peripheral_type)
            logger.debug(f"    Stage 1: Found {len(register_headings)} register headings")
            
            # Stage 2: Process each register individually
            for reg_heading in register_headings:
                register = self._process_individual_register(reg_heading, page_numbers, peripheral_type)
                if register:
                    registers.append(register)
                else:
                    logger.warning(f"      Warning: Failed to process register {reg_heading['name']}")
            
            logger.debug(f"    Stage 2: Successfully processed {len(registers)} registers")
                    
        except Exception as e:
            logger.error(f"    Error in two-stage extraction for {peripheral_type}: {e}")
            
        return registers
    
    def _discover_register_headings(self, page_numbers: List[int], peripheral_type: str) -> List[Dict[str, Any]]:
        """Stage 1: Discover all register headings and their locations."""
        register_headings = []
        
        for page_num in page_numbers:
            if page_num >= len(self.doc):
                continue
                
            text = self._get_page_text(page_num)
            lines = text.split('\n')
            multi_line = False

            for line_num, line in enumerate(lines):
                line = line.strip()
                if not line:
                    continue
                
                # Long titles get split over two consequtive lines
                if multi_line:
                    multi_line = False
                    reg_name = line.strip()
                    register_headings.append({
                        'name': reg_name,
                        'page_num': page_num,
                        'line_num': line_num,
                        'heading_text': line
                    })
                    logger.debug(f"      Found register: {reg_name} on page {page_num}")
                else:
                    # Look for register section headings
                    if self._is_register_section_heading(line, peripheral_type):
                        reg_name = self._extract_register_name_from_heading(line)
                        if reg_name:
                            reg_name = reg_name.strip()
                            register_headings.append({
                                'name': reg_name,
                                'page_num': page_num,
                                'line_num': line_num,
                                'heading_text': line
                            })
                            logger.debug(f"      Found register: {reg_name} on page {page_num}")
                        elif reg_name is None:
                            multi_line = True
        
        return register_headings
    
    def _process_individual_register(self, reg_heading: Dict[str, Any], page_numbers: List[int], peripheral_type: str) -> Optional[Register]:
        """Stage 2: Process an individual register to extract complete definition."""
        reg_name = reg_heading['name']
        start_page = reg_heading['page_num']
        line_num = reg_heading['line_num']
        heading_text = reg_heading['heading_text']
        
        logger.debug(f"      Processing register: {reg_name} start_page={start_page} line_num={line_num} heading={heading_text}")

        # Search forwards until we find the next register header
        bounds = self._find_register_y_bounds(reg_name, start_page)
        logger.debug(f"        bounds={bounds}")
        
        # Search pages starting from register location until we find the next register
        register_summary = {}
        register_description = ""
        bit_fields = []
        register_summary_fields = ['name', 'relative_address', 'description']  
        register_summary_complete = False # Found all fields
        register_summary_split = False # Split over two pages
        
        # Use the previously calculated bounds to limit the search
        ((start_page, start_y), (end_page, end_y)) = bounds

        current_page = start_page

        while current_page <= end_page:
            page_num = current_page
            logger.debug(f"Register: name={reg_name} page={page_num}")
                
            # Use cached methods instead of direct access
            text = self._get_page_text(page_num, sort=True)
            blocks = self._get_page_blocks(page_num, sort=True)
            tables = self._get_page_tables(page_num)

            # Extract register summary info
            if not register_summary_complete:
                continuation = register_summary_split and bool(register_summary)
                page_summary = self._extract_register_summary_from_text(text, reg_name, continuation)
                register_summary.update(page_summary)
                register_summary_split = True
                logging.debug(f"Register Summary: {register_summary} page: {current_page}")
            
            # Check if we have found all fields
            register_summary_complete = all([a in register_summary.keys() for a in register_summary_fields])
            logger.debug(f"Register summary: complete={register_summary_complete}")

            # Extract register description using area-based extraction
            if not register_description and page_num < len(self.doc):
                # REVISIT: this is highly unreliable - check all RDL descriptions
                register_description = self._extract_register_description_from_area(page_num, reg_name)
            
            # Loop over all tables within our bounding box and process bit fields
            for table in tables:
                (_, y0, _, y1) = table.bbox
                # Single Page: parse tables between start_y:end_y
                if start_page == end_page:
                    if y0 > start_y and y1 < end_y:
                        page_bit_fields = self._parse_bit_field_table(table.extract())
                        bit_fields.extend(page_bit_fields)
                # First page: parse tables after start_y
                elif current_page == start_page:
                    if y0 > start_y:
                        page_bit_fields = self._parse_bit_field_table(table.extract())
                        bit_fields.extend(page_bit_fields)
                # Last page: parse tables before end_y
                elif current_page == end_page:
                    if y1 < end_y:
                        page_bit_fields = self._parse_bit_field_table(table.extract())
                        bit_fields.extend(page_bit_fields)
                # Middle pages: parse everything
                else:
                    page_bit_fields = self._parse_bit_field_table(table.extract())
                    bit_fields.extend(page_bit_fields)
                    
            # Move to next page
            current_page += 1

        # Create register if we have the minimum required info
        if register_summary or bit_fields:
            # Use register name from heading as fallback
            display_name = register_summary.get('software_name', reg_name)
            offset = register_summary.get('relative_address', 0)
            description = register_description or register_summary.get('description', '')
            
            register = Register(
                name=display_name,
                offset=offset,
                size=32,
                access='rw',
                description=description
            )

            # Add bit fields
            for bit_field in bit_fields:
                register.add_bit_field(bit_field)
            
            logger.debug(f"        Created register: {display_name} with {len(bit_fields)} bit fields")
            return register
        else:
            logger.error(f"        Failed to find content for register: {reg_name}")
            return None
    
    def _find_register_y_bounds(self, reg_name: str, start_page: int):
        """Forward searches to find the start and end Y bounds of the register definition."""
        current_page = start_page
        start_coord = None
        state = "start"
        multi_line = False
        while True:
            logger.debug(f"        Looking for register {reg_name} on page {current_page}")
            blocks = self._get_page_blocks(current_page, sort=True)

            # Find the register definition
            for block in blocks:
                (_, y0, _, y1, text, _, _) = block
                for line in text.split('\n'):

                    # Look for `Register (<block>) <register_name>`
                    match = re.search(r"Register\s+\(.+?\)\s+([A-Za-z0-9_]+)", line)
                    if match or multi_line:
                        if match:
                            register_name = match.group(1)
                        else:
                            # Handle multi-line case - register name should be on this line
                            register_name = line.strip()
                        multi_line = False

                        if state == "start":
                            if register_name == reg_name:
                                logger.debug(f"        Found definition (start): {register_name}")
                                start_coord = (current_page, y0)
                                state = "end"
                        elif state == "end":
                            logger.debug(f"        Found definition (end): {register_name}")
                            return (start_coord, (current_page, y1))
                        
                    # Look for `Register (<block>)\n<register_name>`
                    elif match := re.search(r"Register\s+\(.+?\)\s*$", line):
                        multi_line = True
                        

            # Increment the page
            current_page += 1

    def _extract_register_summary_from_text(self, text: str, reg_name: str, continuation: bool) -> Dict[str, Any]:
        """Extract register summary information from text block."""
        summary = {}
        lines = text.split('\n')

        register_heading = re.compile(r"Register\s+\([A-Za-z0-9_]+\)\s*([A-Za-z0-9_]+)?")
        register_details = re.compile(r"Register\s+([A-Za-z0-9_]+)\s+Details")

        summary_regex = {
            "Name"            : re.compile(r"^Name\s+(.+)"),
            "Software Name"   : re.compile(r"^Software\sName\s+(.+)"),
            "Relative Address": re.compile(r"^Relative\sAddress\s+(.+)"),
            "Description"     : re.compile(r"^Description\s+(.+)"),
            # "Absolute Address": re.compile(r"^\s+(.+)"),
            # "Width"           : re.compile(r"^\s+(.+)"),
            # "Access Type"     : re.compile(r"^\s+(.+)"),
            # "Reset Value"     : re.compile(r"^\s+(.+)"),
        }
        
        # Look for the register summary block after the register name
        in_summary = continuation
        multi_line = False
        for i, line in enumerate(lines):
            line = line.strip()

            # logger.info(line)

            if in_summary:
                if match := register_details.search(line):
                    in_summary = False
                    logger.debug(f"     Summary: end search at register details for {match.group(1)}")
                    break
                elif match := register_heading.search(line):
                    in_summary = False
                    logger.debug(f"     Summary: end search at register details for {match.group(1)}")
                    break
                else:
                    for linestart,regex in summary_regex.items():
                        if line.startswith(linestart):
                            match = regex.match(line)
                            if not match:
                                logger.error(f"Regex failed on line {line}")
                                exit(1)
                            
                            key = linestart.replace(' ', '_').lower()
                            value = match.group(1)

                            if key in ['relative_address']:
                                value = int(value, 16)

                            summary[key] = value
            else:
                if multi_line:
                    multi_line = False
                    parsed_name = line.strip()
                    if parsed_name == reg_name:
                        in_summary = True
                        continue
                else:
                    if match := register_heading.search(line):
                        if match.group(1) is None:
                            # Multi-line heading, wait until next line to confirm
                            multi_line = True
                        elif match.group(1) == reg_name:
                            in_summary = True
                            continue

            logger.debug(f"    Summary: reg_name={reg_name} in_summary={in_summary} ")
        
        return summary
    
    def _extract_register_description_from_area(self, page_num: int, reg_name: str) -> str:
        """Extract register description from the area below 'Register X Details' heading."""
        # Find the Details heading position using blocks
        details_y = None
        blocks = self._get_page_blocks(page_num)

        logger.debug(f"    Extracting description from register {reg_name} on page {page_num}")
        
        for block in blocks:
            # block format: (x0, y0, x1, y1, "text", block_no, block_type)
            if f"Register {reg_name} Details" in block[4]:
                details_y = block[3]  # y1 (bottom of block)
                break
        
        if not details_y:
            return ""
        
        # Extract text from area below Details heading (up to 150 points down)
        page = self.doc[page_num-1]
        rect = fitz.Rect(0, details_y, page.rect.width, details_y + 250)
        area_text = page.get_text(clip=rect)
        
        # Clean up the extracted text
        lines = area_text.split('\n')
        description_lines = []
        
        for line in lines:
            line = line.strip()

            # Skip empty lines and page headers/footers
            if not line or line.isdigit() or 'UG585' in line or 'Technical Reference Manual' in line:
                continue
            
            # Stop at next register heading
            if line.startswith('Register ('):
                break
            
            # Stop at bit field table headers
            if any(term in line.lower() for term in ['field name', 'bits', 'type', 'reset', 'description']) and len(line.split()) <= 5:
                break
            
            # Stop at register summary headers
            if line in ['Name', 'Software Name', 'Relative Address', 'Absolute Address', 'Width', 'Access Type', 'Reset Value']:
                break
            
            # Collect descriptive sentences
            if (len(line) > 10 and  # Reasonably long
                not line.startswith('0x')):  # Not hex
                # Accept lines with periods or that look like continuation of sentences
                if '.' in line or (description_lines and not line[0].isupper()):
                    description_lines.append(line)
        
        return ' '.join(description_lines).strip()
    
    def _is_register_section_heading(self, line: str, peripheral_type: str) -> bool:
        """Check if line is a register section heading like 'Register (UART) XUARTPS_CR_OFFSET'."""
        pattern = f'Register \\({peripheral_type.upper()}\\)'
        return re.search(pattern, line, re.IGNORECASE) is not None
    
    def _extract_register_name_from_heading(self, line: str) -> str:
        """Extract register name from heading like 'Register (UART) XUARTPS_CR_OFFSET'."""
        # Look for pattern after ") "
        match = re.search(r'Register \([^)]+\)\s*(.+)?', line, re.IGNORECASE)
        if match:
            return match.group(1)
        return ""
    
    def _parse_bit_field_table(self, table_data) -> List:
        """Parse bit field table data into BitField objects."""
        from ..core.models import BitField
        
        bit_fields = []
        instance_name_counts = {}  # Track duplicate instance names

        # Double check this is actually a field table
        table_header = table_data[0]
        if table_header[0] != 'Field Name':
            logger.debug(f"Not a field table, ignoring: {table_header}")
            return []
        
        for row in table_data[1:]:  # Skip header
            try:
                if not row or len(row) < 3:
                    continue
                    
                # Clean row data
                clean_row = []
                for cell in row:
                    if cell:
                        cleaned = str(cell).replace('\n', ' ').replace('\\r', ' ')
                        cleaned = ' '.join(cleaned.split())
                        clean_row.append(cleaned)
                    else:
                        clean_row.append('')
                
                raw_field_name = clean_row[0].strip()
                
                # Handle empty field name - common for single-field registers
                if not raw_field_name or len(raw_field_name) < 1:
                    # Check if this looks like a valid field entry by examining other columns
                    bit_range = clean_row[1].strip() if len(clean_row) > 1 else ""
                    if not bit_range or (':' not in bit_range and not bit_range.isdigit()):
                        # No valid bit range, skip this row
                        continue
                    
                    # This appears to be a valid field with no name
                    # Use a default name based on the bit range
                    if bit_range == "31:0":
                        field_name = "DATA"
                        instance_name = "DATA"
                    else:
                        # Create unique name from bit range
                        field_name = f"FIELD_{bit_range.replace(':', '_')}"
                        instance_name = field_name
                else:
                    # Parse field name normally
                    field_name = raw_field_name
                    instance_name = raw_field_name
                    
                    # Extract instance name from parentheses
                    paren_match = re.search(r'\(([^)]+)\)$', raw_field_name)
                    if paren_match:
                        instance_name = paren_match.group(1)
                        field_name = re.sub(r'\s*\([^)]+\)$', '', raw_field_name).replace(' ', '').replace('\n', '')
                    else:
                        # Clean up field name (remove line breaks and extra spaces)
                        field_name = field_name.replace('\n', '').replace(' ', '')
                
                # Fix column wrapper names
                instance_name = instance_name.replace(' ', '')
                
                # Parse bit range (e.g., "8:8", "7:0")
                bit_range = clean_row[1].strip() if len(clean_row) > 1 else ""
                msb = lsb = 0
                if ':' in bit_range:
                    try:
                        parts = bit_range.split(':')
                        msb = int(parts[0])
                        lsb = int(parts[1])
                    except ValueError:
                        pass
                elif bit_range.isdigit():
                    msb = lsb = int(bit_range)
                
                # Fix instance names that start with digits (prepend underscore)
                if instance_name and instance_name[0].isdigit():
                    instance_name = '_' + instance_name
                
                # Handle duplicate instance names (e.g., multiple RESERVED fields)
                original_instance_name = instance_name
                if instance_name.upper() in ['RESERVED', 'UNUSED', 'RES']:
                    # Always append bit positions for reserved fields
                    instance_name = f"{instance_name}{msb}{lsb}"
                elif instance_name in instance_name_counts:
                    # For other duplicates, append bit positions
                    instance_name = f"{instance_name}{msb}{lsb}"
                
                # Track all instance names to detect duplicates
                instance_name_counts[instance_name] = instance_name_counts.get(instance_name, 0) + 1
                
                # Parse access type
                access = 'rw'  # default
                if len(clean_row) > 2:
                    type_str = clean_row[2].lower().strip()
                    if type_str in ['rw', 'ro', 'wo', 'r/w', 'r/o', 'w/o']:
                        access = type_str.replace('/', '')
                
                # Parse description
                description = ''
                if len(clean_row) > 4:
                    description = clean_row[4].strip()
                elif len(clean_row) > 3:
                    description = clean_row[3].strip()

                # Special case handling for trailing slash on 1 field.
                description = description.rstrip('\\')
                
                # Parse reset value
                reset_value = '0'  # default
                if len(clean_row) > 3:
                    reset_str = clean_row[3].strip()
                    if reset_str and reset_str.lower() != 'description':
                        reset_value = reset_str

                bit_field = BitField(
                    name=field_name,  # Full name: "XUARTPS_CR_STOPBRK"
                    msb=msb,
                    lsb=lsb,
                    access=access,
                    reset_value=reset_value,
                    description=description
                )
                # Store instance name for SystemRDL generation
                bit_field.instance_name = instance_name  # "STOPBRK"
                
                bit_fields.append(bit_field)
                
            except Exception as e:
                logger.error(f"        Error parsing bit field row {row}: {e}")
                continue
        
        return bit_fields
    
    def _convert_access_type(self, access: str) -> str:
        """Convert TRM access type to standard access type."""
        access_map = {
            'rw': 'rw',
            'ro': 'ro', 
            'wo': 'wo',
            'wtc': 'rw',  # Write to clear
            'w1c': 'rw',  # Write 1 to clear
            'mixed': 'rw'
        }
        return access_map.get(access.lower(), 'rw')
    
    def validate_extraction(self, peripheral_filter: Optional[List[str]] = None) -> Dict[str, Any]:
        """Validate extraction results."""
        soc = self.parse(peripheral_filter=peripheral_filter)
        
        total_regfiles = len(soc.regfiles)
        total_instances = len(soc.instances)
        total_registers = sum(len(regfile.registers) for regfile in soc.regfiles.values())
        
        return {
            'total_regfiles': total_regfiles,
            'total_instances': total_instances,
            'total_registers': total_registers,
            'target_instances': 50,  # From TRM: "50 modules"
            'target_registers': 2040,  # From TRM: "2040 registers"
            'instances_coverage': total_instances / 50 * 100,
            'registers_coverage': total_registers / 2040 * 100 if total_registers > 0 else 0
        }