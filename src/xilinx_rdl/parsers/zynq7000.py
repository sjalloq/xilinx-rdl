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
    
    def parse(self, peripheral_filter: Optional[List[str]] = None) -> SoC:
        """Parse the complete Zynq-7000 TRM and return SoC model.
        
        Args:
            peripheral_filter: Optional list of peripheral types to extract (e.g., ['ITM', 'UART'])
        """
        print("Parsing Zynq-7000 TRM...")
        
        # Create SoC model
        soc = SoC(
            name="Zynq-7000",
            description="Xilinx Zynq-7000 All Programmable SoC"
        )
        
        # Step 1: Extract module summary to get all peripheral instances
        modules = self.extract_module_summary()
        print(f"Found {len(modules)} peripheral instances in Module Summary")
        
        # Step 2: Group modules by peripheral type to create regfiles
        regfile_groups = self._group_modules_by_type(modules)
        
        # Apply peripheral filter if provided
        if peripheral_filter:
            filtered_groups = {}
            for peripheral_type, instances in regfile_groups.items():
                # Check if any filter matches this peripheral type (partial match allowed)
                for filter_name in peripheral_filter:
                    if filter_name in peripheral_type.upper() or peripheral_type.upper() in filter_name:
                        filtered_groups[peripheral_type] = instances
                        break
            regfile_groups = filtered_groups
            print(f"Filtered to {len(regfile_groups)} peripheral types: {', '.join(regfile_groups.keys())}")
        
        # Step 2.5: Build page index for all peripherals in one pass
        print("\nBuilding page index for all peripherals...")
        page_index = self._build_peripheral_page_index(modules)
        print(f"Page index built: {sum(len(pages) for pages in page_index.values())} total page references")
        
        # Step 3: Extract register definitions for each peripheral type
        for peripheral_type, instances in regfile_groups.items():
            print(f"\nExtracting registers for {peripheral_type}...")
            
            # Create regfile for this peripheral type
            regfile = RegisterFile(
                name=peripheral_type.upper(),
                description=f"{peripheral_type} register definitions"
            )
            
            # Extract registers (use first instance to get register structure)
            # Pass the pre-built page index for efficiency
            registers = self._extract_peripheral_registers(peripheral_type, instances[0], page_index)
            
            if registers:
                for register in registers:
                    regfile.add_register(register)
                
                # Add regfile to SoC
                soc.add_regfile(regfile)
                print(f"  Added regfile '{regfile.name}' with {len(registers)} registers")
                
                # Add all instances for this peripheral type
                for instance_info in instances:
                    # Validate and parse base address
                    addr_str = instance_info['starting_address']
                    try:
                        if addr_str.startswith('0x'):
                            base_address = int(addr_str, 16)
                        else:
                            print(f"    Warning: Invalid address format '{addr_str}' for {instance_info['instance_name']}, skipping")
                            continue
                    except ValueError:
                        print(f"    Warning: Could not parse address '{addr_str}' for {instance_info['instance_name']}, skipping")
                        continue
                    
                    instance = PeripheralInstance(
                        instance_name=instance_info['instance_name'],
                        regfile_name=regfile.name,
                        base_address=base_address,
                        description=instance_info['description']
                    )
                    soc.add_instance(instance)
            else:
                print(f"  No registers found for {peripheral_type}")
                exit(1)
        
        return soc
    
    def extract_module_summary(self) -> List[Dict[str, Any]]:
        """Extract the Module Summary table to get all peripheral instances."""
        print(f"Extracting Module Summary from page {self.module_summary_page}...")
        
        modules = []
        
        # Module Summary spans multiple pages, search around the target page
        for search_page in range(self.module_summary_page - 2, self.module_summary_page + 5):
            if search_page < 0 or search_page >= len(self.doc):
                continue
            
            page = self.doc[search_page]
            tables = list(page.find_tables())
            
            for table in tables:
                table_data = table.extract()
                
                # Look for Module Summary table format
                if (table_data and len(table_data[0]) >= 3 and 
                    ('Module Name' in str(table_data[0]) or 'Module' in str(table_data[0])) and 
                    ('Type' in str(table_data[0]) or 'Address' in str(table_data[0]))):
                    
                    print(f"  Found Module Summary table on page {search_page} with {len(table_data)} rows")
                    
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
        
        print(f"Total modules extracted: {len(modules)}")
        return modules
    
    def _parse_module_names(self, module_name: str, module_type: str) -> Tuple[str, str]:
        """Parse module name using regex to extract peripheral type and instance."""
        # Pattern: peripheral_name + optional digit  
        match = re.match(r'^([a-zA-Z_]+?)(\d*)$', module_name.lower())
        if match:
            peripheral_base = match.group(1).upper()
            instance_num = match.group(2)
            
            if instance_num:
                return f"{peripheral_base}{instance_num}", peripheral_base
            else:
                return peripheral_base, peripheral_base
        
        # Fallback for complex names - use module_name as instance, module_type as peripheral
        clean_instance = module_name.upper().replace(' ', '_')
        clean_peripheral = module_type.upper().replace(' ', '_') if module_type else clean_instance
        return clean_instance, clean_peripheral
    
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
        
        print(f"  Looking for {len(module_types)} module types from Module Summary:")
        for peripheral, module_type in sorted(peripheral_to_module_type.items()):
            print(f"    {peripheral} → {module_type}")
        
        # Get PDF table of contents
        toc = self.doc.get_toc()
        if not toc:
            print("  ERROR: No TOC found")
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
                    print(f"    ERROR: not match on {title}")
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
                print(f"    Module {module_type_clean}:  start={start} end={end}")
                for page in range(start,end+1):
                    peripheral_sections[peripheral_type].append(page)

        # Build page ranges for each peripheral
        for peripheral_type in peripheral_to_module_type.keys():
            if peripheral_type in peripheral_sections:
                pages = sorted(set(peripheral_sections[peripheral_type]))
                page_index[peripheral_type.lower()] = pages
                print(f"    {peripheral_type}: {len(pages)} pages from TOC ({pages[0]}-{pages[-1]})")
            else:
                print(f"    {peripheral_type}: Not found in TOC")
                page_index[peripheral_type.lower()] = []
        
        total_pages = sum(len(pages) for pages in page_index.values())
        print(f"  Built page index from TOC: {total_pages} total page references")
        
        return page_index
    
    
    def _extract_peripheral_registers(self, peripheral_type: str, instance_info: Dict[str, Any], page_index: Dict[str, List[int]]) -> List[Register]:
        """Extract registers for a specific peripheral type using generic extraction."""
        return self._extract_generic_registers(peripheral_type, instance_info, page_index)
    
    def _extract_generic_registers(self, peripheral_type: str, instance_info: Dict[str, Any], page_index: Dict[str, List[int]]) -> List[Register]:
        """Generic register extractor that works across all pages for a peripheral type."""
        print(f"  Using generic extractor for {peripheral_type}...")
        
        registers = []
        peripheral_name = instance_info.get('name', '').lower()
        raw_module_type = instance_info.get('type', '')
        # Clean module type - remove extra spaces from PDF text wrapping  
        module_type = raw_module_type.replace(' ', '').upper() if raw_module_type else ''

        print(f"    peripheral_name: {peripheral_name}, type: {peripheral_type}, module_type: {module_type}")
        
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
            print(f"    Found potential {peripheral_type} content on pages: {found_pages}") 
        
        # Extract registers using multi-page approach with correct module type
        registers = self._extract_registers_from_multiple_pages(found_pages, module_type)
        
        return registers
    
    def _extract_registers_from_multiple_pages(self, page_numbers: List[int], peripheral_type: str) -> List[Register]:
        """Extract registers using two-stage approach: discovery then processing."""
        registers = []
        
        try:
            # Stage 1: Discover all register headings
            register_headings = self._discover_register_headings(page_numbers, peripheral_type)
            print(f"    Stage 1: Found {len(register_headings)} register headings")
            
            # Stage 2: Process each register individually
            for reg_heading in register_headings:
                register = self._process_individual_register(reg_heading, page_numbers, peripheral_type)
                if register:
                    registers.append(register)
                else:
                    print(f"      Warning: Failed to process register {reg_heading['name']}")
            
            print(f"    Stage 2: Successfully processed {len(registers)} registers")
                    
        except Exception as e:
            print(f"    Error in two-stage extraction for {peripheral_type}: {e}")
            
        return registers
    
    def _discover_register_headings(self, page_numbers: List[int], peripheral_type: str) -> List[Dict[str, Any]]:
        """Stage 1: Discover all register headings and their locations."""
        register_headings = []
        
        for page_num in page_numbers:
            if page_num >= len(self.doc):
                continue
                
            page = self.doc[page_num]
            text = page.get_text()
            lines = text.split('\n')
            
            for line_num, line in enumerate(lines):
                line = line.strip()
                if not line:
                    continue
                
                # Look for register section headings
                if self._is_register_section_heading(line, peripheral_type):
                    reg_name = self._extract_register_name_from_heading(line)
                    if reg_name:
                        register_headings.append({
                            'name': reg_name,
                            'page_num': page_num,
                            'line_num': line_num,
                            'heading_text': line
                        })
                        print(f"      Found register: {reg_name} on page {page_num}")
        
        return register_headings
    
    def _process_individual_register(self, reg_heading: Dict[str, Any], page_numbers: List[int], peripheral_type: str) -> Optional[Register]:
        """Stage 2: Process an individual register to extract complete definition."""
        reg_name = reg_heading['name']
        start_page = reg_heading['page_num']
        line_num = reg_heading['line_num']
        heading_text = reg_heading['heading_text']
        
        print(f"      Processing register: {reg_name} start_page={start_page} line_num={line_num} heading={heading_text}")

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
                
            page = self.doc[page_num]
            text = page.get_text(sort=True)
            tables = list(page.find_tables())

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

            # Extract register summary info
            if not register_summary_complete:
                continuation = register_summary_split and bool(register_summary)
                page_summary = self._extract_register_summary_from_text(text, reg_name, continuation)
                register_summary.update(page_summary)
                register_summary_split = True
                logging.debug(f"Register Summary: {register_summary}")
            
            # Check if we have found all fields
            register_summary_complete = all([a in register_summary.keys() for a in register_summary_fields])
            logger.debug(f"Register summary: complete={register_summary_complete}")

            # Extract register description using area-based extraction
            if not register_description and page_num < len(self.doc):
                register_description = self._extract_register_description_from_area(page, reg_name)
            
            # # Find bit field table for this specific register  
            # # For the start page, use position-based matching
            # if page_num == start_page:
            #     # print("Start page")
            #     # bit_field_table = self._find_bit_field_table_for_specific_register(page, reg_name)
            #     bit_field_table = self._find_bit_field_table_after_summary(page, reg_name)
            #     # if bit_field_table:
            #         # print(bit_field_table.extract())
            # else:
            #     # For continuation pages, just find any bit field table
            #     # print("Continuation")
            #     bit_field_table = self._find_any_bit_field_table(page)
            #     # print(bit_field_table.extract())
                
            # if bit_field_table:
            #     page_bit_fields = self._parse_bit_field_table(bit_field_table.extract())
            #     # print(page_bit_fields)
            #     # for bit_field in page_bit_fields:
            #         # print(f"lsb={bit_field.lsb}")
            #     bit_fields.extend(page_bit_fields)

            #     # Check if this page contains the start of the next register
            #     # If so, we've found all bit fields for the current register
            #     if self._page_contains_next_register(text, reg_name, peripheral_type.upper()):
            #         break
            
            # Move to next page
            current_page += 1

        # for bit_field in bit_fields:
            # print(f"bit_field={bit_field}")
        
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
            
            print(f"        Created register: {display_name} with {len(bit_fields)} bit fields")
            return register
        else:
            print(f"        Failed to find content for register: {reg_name}")
            return None
    
    def _find_register_y_bounds(self, reg_name: str, start_page: int):
        """Forward searches to find the start and end Y bounds of the register definition."""
        current_page = start_page
        start_coord = None
        state = "start"
        while True:
            logger.debug(f"        Looking for register {reg_name} on page {current_page}")
            page = self.doc[current_page]
            blocks = page.get_text("blocks", sort=True)

            # Find the register definition
            for block in blocks:
                (_, y0, _, y1, text, _, _) = block
                for line in text.split('\n'):
                    if match := re.search(r"Register\s+\(.+?\)\s+([A-Za-z0-9_]+)", line):
                        register_name = match.group(1)

                        if state == "start":
                            if register_name == reg_name:
                                logger.debug(f"        Found definition (start): {register_name}")
                                start_coord = (current_page, y0)
                                state = "end"
                        elif state == "end":
                            logger.debug(f"        Found definition (end): {register_name}")
                            return (start_coord, (current_page, y1))

            # Increment the page
            current_page += 1

    def _extract_register_summary_from_text(self, text: str, reg_name: str, continuation: bool) -> Dict[str, Any]:
        """Extract register summary information from text block."""
        summary = {}
        lines = text.split('\n')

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
        for i, line in enumerate(lines):
            line = line.strip()

            if reg_name == "CTCR":
                logger.debug(f"CRCR: in_summary={in_summary} continuation={continuation} : {line}")

            if line.startswith('Register ') and reg_name in line and ' Details' in line:
                in_summary = False
                break
            
            if line.startswith('Register ') and reg_name in line:
                in_summary = True
                continue

            if in_summary:
                for linestart,regex in summary_regex.items():
                    if line.startswith(linestart):
                        match = regex.match(line)
                        if not match:
                            print(f"Regex failed on line {line}")
                            exit(1)
                        
                        key = linestart.replace(' ', '_').lower()
                        value = match.group(1)

                        if key in ['relative_address']:
                            value = int(value, 16)

                        summary[key] = value
        
        # print(f">> summary={summary}")
        return summary
    
    def _extract_register_description_from_text(self, text: str, reg_name: str) -> str:
        """Extract register description from free-flowing text."""
        # This method is now deprecated - we extract directly from page in _process_individual_register
        return ""
    
    def _extract_register_description_from_area(self, page, reg_name: str) -> str:
        """Extract register description from the area below 'Register X Details' heading."""
        # Find the Details heading position using blocks
        details_y = None
        blocks = page.get_text("blocks")
        
        for block in blocks:
            # block format: (x0, y0, x1, y1, "text", block_no, block_type)
            if f"Register {reg_name} Details" in block[4]:
                details_y = block[3]  # y1 (bottom of block)
                break
        
        if not details_y:
            return ""
        
        # Extract text from area below Details heading (up to 150 points down)
        rect = fitz.Rect(0, details_y, page.rect.width, details_y + 150)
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
    
    def _find_bit_field_table_after_summary(self, page, reg_name: str) -> Optional[any]:
      """Find bit field table that appears after the register summary."""
      # Find register summary position
      summary_y_position = None
      blocks = page.get_text("blocks")

      # Look for register name or summary patterns
      for block in blocks:
          block_text = block[4]
          if reg_name in block_text and any(keyword in block_text for keyword in ['Name', 'Software Name', 'Relative Address']):
              summary_y_position = block[3]  # y1 (bottom of block)
              break

      if summary_y_position is None:
          return self._find_any_bit_field_table(page)  # Fallback

      # Find tables that appear after the summary
      tables = list(page.find_tables())
      for table in tables:
          if self._is_bit_field_table(table) and table.bbox[1] > summary_y_position:
              return table

      return None
    
    def _is_bit_field_table(self, table) -> bool:
        table_data = table.extract()
        header_row = str(table_data[0]).lower()

        # Check if this is a bit field table
        if (any(term in header_row for term in ['field name']) and
            any(term in header_row for term in ['bits']) and
            any(term in header_row for term in ['type']) and
            len(table_data[0]) >= 4):
            return True
        return False
    
    def _find_bit_field_table_for_specific_register(self, page, reg_name: str) -> Optional[any]:
        """Find bit field table that belongs to a specific register using position-based matching."""
        # First find the register's position on the page
        register_y_position = None
        blocks = page.get_text("blocks")
        
        # Find either the register heading or details heading
        for block in blocks:
            block_text = block[4]
            if (f"Register {reg_name} Details" in block_text or 
                f"Register (UART) {reg_name}" in block_text):
                register_y_position = block[1]  # y0 (top of block)
                break
        
        if register_y_position is None:
            print(f"        Could not find register position for {reg_name}")
            return None
        
        # Now find bit field tables that appear after this register
        tables = list(page.find_tables())
        best_table = None
        best_distance = float('inf')
        
        for table in tables:
            table_data = table.extract()
            if not table_data or len(table_data) < 2:
                continue
                
            header_row = str(table_data[0]).lower()
            
            # Check if this is a bit field table
            if (any(term in header_row for term in ['field name']) and
                any(term in header_row for term in ['bits']) and
                any(term in header_row for term in ['type']) and
                len(table_data[0]) >= 4):
                
                # Get table position (approximate from table bbox)
                table_bbox = table.bbox
                if table_bbox and len(table_bbox) >= 2:
                    table_y = table_bbox[1]
                    
                    # Table must be below the register heading
                    if table_y > register_y_position:
                        distance = table_y - register_y_position
                        
                        # Check if this table could belong to our register
                        if self._table_belongs_to_register(table_data, reg_name):
                            if distance < best_distance:
                                best_table = table
                                best_distance = distance
        
        return best_table
    
    def _find_any_bit_field_table(self, page) -> Optional[any]:
        """Find any bit field table on the page (used for continuation pages)."""
        tables = list(page.find_tables())
        
        for table in tables:
            table_data = table.extract()
            if not table_data or len(table_data) < 2:
                continue
                
            header_row = str(table_data[0]).lower()
            
            # Check if this is a bit field table
            if (any(term in header_row for term in ['field name']) and
                any(term in header_row for term in ['bits']) and
                any(term in header_row for term in ['type']) and
                len(table_data[0]) >= 4):
                return table
        
        return None
    
    def _table_belongs_to_register(self, table_data, reg_name: str) -> bool:
        """Check if a bit field table belongs to a specific register."""
        # Method 1: Strong matching - look for register name patterns in bit field names
        reg_base = reg_name.replace('_OFFSET', '').replace('XUARTPS_', '')
        strong_matches = 0

        return True
        
        for row in table_data[1:]:  # Skip header
            if row and len(row) > 0:
                field_name = str(row[0]).upper()
                
                # Strong evidence this table belongs to the register
                if reg_base.upper() in field_name or reg_name.replace('_OFFSET', '').upper() in field_name:
                    strong_matches += 1
                
                # Specific register patterns
                if reg_name == 'XUARTPS_CR_OFFSET' and any(term in field_name for term in ['CR_', 'STOPBRK', 'STARTBRK', 'TORST']):
                    strong_matches += 1
                elif reg_name == 'XUARTPS_MR_OFFSET' and any(term in field_name for term in ['MR_', 'CHMODE', 'NBSTOP', 'PAR', 'CHRL']):
                    strong_matches += 1
                elif reg_name == 'XUARTPS_IER_OFFSET' and 'IXR_' in field_name and any(term in field_name for term in ['TOVR', 'TNFUL', 'TTRIG']):
                    strong_matches += 1
                elif reg_name == 'XUARTPS_IDR_OFFSET' and 'IXR_' in field_name and any(term in field_name for term in ['RXFULL', 'RXEMPTY', 'RXOVR']):
                    strong_matches += 1
                elif reg_name == 'XUARTPS_FIFO_OFFSET' and field_name == 'FIFO':
                    strong_matches += 1
                elif reg_name == 'XUARTPS_RXTOUT_OFFSET' and field_name in ['RTO', 'RESERVED']:
                    strong_matches += 1
                elif reg_name == 'XUARTPS_RXWM_OFFSET' and field_name in ['RTRIG']:
                    strong_matches += 1
                elif reg_name == 'Baud_rate_divider_reg0' and field_name in ['BDIV']:
                    strong_matches += 1
                elif reg_name == 'Flow_delay_reg0' and field_name in ['FDEL']:
                    strong_matches += 1
                elif reg_name == 'Tx_FIFO_trigger_level0' and field_name in ['TTRIG']:
                    strong_matches += 1
        
        # Require at least one strong match to assign table to register
        return strong_matches > 0
    
    def _is_register_section_heading(self, line: str, peripheral_type: str) -> bool:
        """Check if line is a register section heading like 'Register (UART) XUARTPS_CR_OFFSET'."""
        pattern = f'Register \\({peripheral_type.upper()}\\)'
        return re.search(pattern, line, re.IGNORECASE) is not None
    
    def _extract_register_name_from_heading(self, line: str) -> str:
        """Extract register name from heading like 'Register (UART) XUARTPS_CR_OFFSET'."""
        # Look for pattern after ") "
        match = re.search(r'Register \([^)]+\)\s+(.+)', line, re.IGNORECASE)
        if match:
            return match.group(1).strip()
        return ""
    
    def _is_register_details_heading(self, line: str, reg_name: str) -> bool:
        """Check if line is 'Register REG_NAME Details'."""
        if reg_name:
            pattern = f'Register {re.escape(reg_name)} Details'
            return re.search(pattern, line, re.IGNORECASE) is not None
        return False
    
    def _page_contains_next_register(self, page_text: str, current_reg_name: str, peripheral_type: str) -> bool:
        """Check if page contains the start of a different register."""
        lines = page_text.split('\n')
        
        for line in lines:
            line = line.strip()
            if not line:
                continue
                
            # Check if this is a register section heading
            if self._is_register_section_heading(line, peripheral_type):
                next_reg_name = self._extract_register_name_from_heading(line)
                # Make sure it's a different register (not the current one)
                if next_reg_name and next_reg_name != current_reg_name:
                    return True
        
        return False
    
    def _is_heading(self, line: str) -> bool:
        """Check if line appears to be a heading."""
        return (line.startswith('Register ') or 
                'Details' in line or
                line.isupper() and len(line) > 10)
    
    def _parse_summary_line(self, line: str, summary: Dict[str, str]) -> None:
        """Parse a summary line like 'Software Name    BAUDGEN'."""
        # Look for key-value pairs separated by tabs/spaces
        if '\t' in line:
            parts = line.split('\t', 1)
        elif '  ' in line:  # Multiple spaces
            parts = re.split(r'\s{2,}', line, 1)
        else:
            return
            
        if len(parts) == 2:
            key = parts[0].strip().lower().replace(' ', '_')
            value = parts[1].strip()
            summary[key] = value
    
    def _find_bit_field_table_on_page(self, tables) -> Optional[any]:
        """Find bit field table on current page."""
        for table in tables:
            table_data = table.extract()
            if table_data and len(table_data) > 0:
                header_row = str(table_data[0]).lower()
                if (any(term in header_row for term in ['field name']) and
                    any(term in header_row for term in ['bits']) and
                    any(term in header_row for term in ['type'])):
                    return table
        return None
    
    def _create_register_from_summary_and_table(self, summary: Dict[str, str], description: str, bit_field_table) -> Optional[Register]:
        """Create a complete register from summary info and bit field table."""
        try:
            # Extract key info from summary
            reg_name = summary.get('reg_name', '')
            software_name = summary.get('software_name', '')
            relative_address = summary.get('relative_address', '0x0')
            
            # Parse address
            offset = 0
            if relative_address.startswith('0x'):
                try:
                    offset = int(relative_address, 16)
                except ValueError:
                    pass
            
            # Use software name if available, otherwise clean reg name
            display_name = software_name if software_name else reg_name
            
            # Create register
            register = Register(
                name=display_name,
                offset=offset,
                size=32,
                access='rw',
                description=description.strip()
            )
            
            # Parse bit field table
            table_data = bit_field_table.extract()
            if table_data:
                bit_fields = self._parse_bit_field_table(table_data)
                for bit_field in bit_fields:
                    register.add_bit_field(bit_field)
            
            return register
            
        except Exception as e:
            print(f"      Error creating register from summary: {e}")
            return None
    
    # def _build_complete_register_from_pages(self, reg_info: Dict[str, any], page_numbers: List[int], peripheral_type: str) -> Optional[Register]:
    #     """Build a complete register by searching for its bit field table across multiple pages."""
    #     try:
    #         # Find bit field table for this register across all pages
    #         bit_fields = []
    #         register_description = reg_info.get('description', '')
            
    #         for page_num in page_numbers:
    #             if page_num >= len(self.doc):
    #                 continue
                    
    #             page = self.doc[page_num]
    #             tables = list(page.find_tables())
    #             text = page.get_text()
                
    #             # Look for bit field table for this register on any page
    #             page_bit_fields = self._find_bit_fields_for_register(reg_info, tables, text)
    #             if page_bit_fields:
    #                 bit_fields.extend(page_bit_fields)
                    
    #                 # Also extract additional description from this page
    #                 page_description = self._extract_register_description(reg_info, text)
    #                 if page_description and len(page_description) > len(register_description):
    #                     register_description = page_description
    #                 break
            
    #         # Create register
    #         register = Register(
    #             name=reg_info['register_id'],
    #             offset=reg_info['offset'],
    #             size=32,  # Default size
    #             access='rw',  # Default access, could be enhanced
    #             description=register_description
    #         )
            
    #         # Add bit fields
    #         for bit_field in bit_fields:
    #             register.add_bit_field(bit_field)
            
    #         return register
            
    #     except Exception as e:
    #         print(f"      Error building register {reg_info.get('register_id', 'unknown')}: {e}")
    #         return None
    
    def _page_contains_register_details(self, reg_info: Dict[str, any], text: str) -> bool:
        """Check if a page contains detailed information for a specific register."""
        register_names = [reg_info['raw_name'], reg_info['clean_name'], reg_info['register_id']]
        
        # Look for "Register REGNAME Details" pattern
        text_lower = text.lower()
        for name in register_names:
            name_lower = name.lower()
            # Check for "Register NAME Details" pattern
            if f"register {name_lower} details" in text_lower:
                return True
            # Also check for register name appearing with "details" nearby
            if name_lower in text_lower and 'details' in text_lower:
                # Make sure they're reasonably close (within 100 characters)
                name_pos = text_lower.find(name_lower)
                details_pos = text_lower.find('details')
                if name_pos >= 0 and details_pos >= 0 and abs(name_pos - details_pos) < 100:
                    return True
        
        return False
    
    # def _extract_registers_from_page(self, page_num: int, peripheral_type: str) -> List[Register]:
    #     """Extract register information from a specific page using proper two-stage parsing."""
    #     registers = []
        
    #     try:
    #         page = self.doc[page_num]
    #         tables = list(page.find_tables())
    #         text = page.get_text()
            
    #         # Stage 1: Find Register Summary table (lists all registers with addresses)
    #         register_summary = self._find_register_summary_table(tables)
    #         if register_summary:
    #             # Parse register definitions from summary
    #             summary_registers = self._parse_register_summary_table(register_summary)
                
    #             # Stage 2: For each register, find its detailed bit field definition
    #             for reg_info in summary_registers:
    #                 register = self._build_complete_register(reg_info, tables, text, page_num)
    #                 if register:
    #                     registers.append(register)
    #         else:
    #             # Fallback: try to extract individual registers if no summary found
    #             registers = self._extract_individual_registers(tables, text)
                                
    #     except Exception as e:
    #         print(f"      Error processing page {page_num}: {e}")
        
    #     return registers
    
    def _find_register_summary_table(self, tables) -> Optional[any]:
        """Find the Register Summary table that lists all registers with addresses."""
        for table in tables:
            table_data = table.extract()
            if not table_data or len(table_data) < 2:
                continue
                
            header_row = str(table_data[0]).lower()
            
            # Look for Register Summary table patterns (Register Name + Address columns)
            if (any(term in header_row for term in ['register name']) and
                any(term in header_row for term in ['address', 'offset']) and
                len(table_data[0]) >= 3):
                return table
        
        return None
    
    def _parse_register_summary_table(self, table) -> List[Dict[str, any]]:
        """Parse the Register Summary table to extract basic register info."""
        registers = []
        table_data = table.extract()
        
        if not table_data or len(table_data) < 2:
            return registers
            
        for row in table_data[1:]:  # Skip header
            if self._is_valid_register_row(row):
                reg_info = self._parse_register_summary_row_new(row)
                if reg_info:
                    registers.append(reg_info)
        
        return registers
    
    def _parse_register_summary_row_new(self, row: List[str]) -> Optional[Dict[str, any]]:
        """Parse a row from Register Summary table."""
        try:
            clean_row = []
            for cell in row:
                if cell:
                    cleaned = str(cell).replace('\n', ' ').replace('\\r', ' ')
                    cleaned = ' '.join(cleaned.split())
                    clean_row.append(cleaned)
                else:
                    clean_row.append('')
            
            if len(clean_row) < 2:
                return None
                
            raw_name = clean_row[0].strip()
            if not raw_name or len(raw_name) < 2:
                return None
            
            # Clean register name and extract ID
            name = raw_name.replace(' ', '')
            register_id = name
            
            paren_match = re.search(r'\(([^)]+)\)$', name)
            if paren_match:
                register_id = paren_match.group(1)
                name = re.sub(r'\s*\([^)]+\)$', '', raw_name).replace(' ', '')
            
            # Find address/offset
            offset = 0
            for i in range(1, min(4, len(clean_row))):
                addr_str = clean_row[i].strip()
                if addr_str.startswith('0x'):
                    try:
                        offset = int(addr_str, 16)
                        break
                    except ValueError:
                        continue
            
            # Extract description (usually last column)
            description = ''
            if len(clean_row) > 2:
                desc_candidate = clean_row[-1].strip()
                if len(desc_candidate) > 5 and not desc_candidate.startswith('0x'):
                    description = desc_candidate
            
            return {
                'raw_name': raw_name,
                'clean_name': name,
                'register_id': register_id,
                'offset': offset,
                'description': description
            }
            
        except Exception as e:
            print(f"      Error parsing register summary row {row}: {e}")
            return None
    
    def _build_complete_register(self, reg_info: Dict[str, any], tables, text: str, page_num: int) -> Optional[Register]:
        """Build a complete register with bit fields from register info and detailed tables."""
        try:
            # Find bit field table for this register
            bit_fields = self._find_bit_fields_for_register(reg_info, tables, text)
            
            # Extract additional description from free-flowing text
            full_description = self._extract_register_description(reg_info, text)
            
            # Create register with bit fields
            register = Register(
                name=reg_info['register_id'],
                offset=reg_info['offset'],
                size=32,  # Default size
                access='rw',  # Default access
                description=full_description or reg_info['description']
            )
            
            # Add bit fields if found
            for bit_field in bit_fields:
                register.add_bit_field(bit_field)
            
            return register
            
        except Exception as e:
            print(f"      Error building complete register for {reg_info.get('register_id', 'unknown')}: {e}")
            return None
    
    def _find_bit_fields_for_register(self, reg_info: Dict[str, any], tables, text: str) -> List:
        """Find bit field definitions for a specific register."""
        bit_fields = []
        
        # Look for bit field table (Field Name, Bits, Type, Reset, Description)
        for table in tables:
            table_data = table.extract()
            if not table_data or len(table_data) < 2:
                continue
                
            header_row = str(table_data[0]).lower()
            
            # Check if this is a bit field table (Field Name + Bits + Type columns)
            if (any(term in header_row for term in ['field name']) and
                any(term in header_row for term in ['bits']) and
                any(term in header_row for term in ['type']) and
                len(table_data[0]) >= 4):
                
                # Check if this table is for our register by looking at surrounding text
                if self._is_bit_field_table_for_register(reg_info, table, text):
                    bit_fields = self._parse_bit_field_table(table_data)
                    break
        
        return bit_fields
    
    def _is_bit_field_table_for_register(self, reg_info: Dict[str, any], table, text: str) -> bool:
        """Check if a bit field table belongs to a specific register."""
        register_names = [reg_info['raw_name'], reg_info['clean_name'], reg_info['register_id']]
        
        # Look for register name patterns in the bit field table data itself
        table_data = table.extract()
        if table_data:
            for row in table_data:
                for cell in row:
                    if cell:
                        cell_str = str(cell).upper()
                        for name in register_names:
                            # Look for register name components in bit field names
                            # e.g., "XUARTPS_CR_STOPBRK" contains "CR" from "XUARTPS_CR_OFFSET"
                            if name.upper() in cell_str:
                                return True
                            
                            # Also check for abbreviated patterns
                            # e.g., "STOPBRK" might be a field in "XUARTPS_CR_OFFSET"
                            if '_CR_' in name.upper() and '_CR_' in cell_str:
                                return True
        
        # Fallback: look for register name in surrounding text
        text_lower = text.lower()
        for name in register_names:
            if name.lower() in text_lower:
                return True
        
        return False  # Don't default to true - be more selective
    
    def _parse_bit_field_table(self, table_data) -> List:
        """Parse bit field table data into BitField objects."""
        from ..core.models import BitField
        
        bit_fields = []
        instance_name_counts = {}  # Track duplicate instance names

        # Double check this is actually a field table
        table_header = table_data[0]
        if table_header[0] != 'Field Name':
            logger.warning(f"Not a field table, ignoring: {table_header}")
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
                        field_name = field_name.replace('\n', '').replace(' ', '_')
                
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
                print(f"        Error parsing bit field row {row}: {e}")
                continue
        
        return bit_fields
    
    def _extract_register_description(self, reg_info: Dict[str, any], text: str) -> str:
        """Extract free-flowing register description from text."""
        # For now, use the summary description
        # TODO: Could be enhanced to extract detailed text between summary and bit field table
        return reg_info.get('description', '')
    
    def _extract_individual_registers(self, tables, text: str) -> List[Register]:
        """Fallback method to extract individual registers when no summary table found."""
        # This is the old logic as fallback
        registers = []
        
        for table in tables:
            table_data = table.extract()
            if not table_data or len(table_data) < 2:
                continue
                
            header_row = str(table_data[0]).lower()
            
            # Look for any register-like tables
            if any(keyword in header_row for keyword in ['register', 'name', 'address', 'offset']):
                for row in table_data[1:]:
                    if self._is_valid_register_row(row):
                        register = self._parse_register_summary_row(row, len(table_data[0]))
                        if register:
                            registers.append(register)
        
        return registers
    
    def _is_valid_register_row(self, row: List[str]) -> bool:
        """Check if a table row represents a valid register."""
        if not row or len(row) < 2:
            return False
            
        first_col = str(row[0]).strip()
        second_col = str(row[1]).strip()
        
        # Must have non-empty first column
        if not first_col or len(first_col) < 2:
            return False
            
        # Skip obvious non-register rows
        skip_patterns = ['total', 'note:', 'table', 'register name', 'offset', 'bits', 'field']
        if any(pattern in first_col.lower() for pattern in skip_patterns):
            return False
            
        # Second column should be address, number, or description
        return True
    
    def _parse_register_summary_row(self, row: List[str], num_cols: int) -> Optional[Register]:
        """Parse a register summary table row into a Register object."""
        try:
            # Clean up row data - handle newlines and normalize whitespace
            clean_row = []
            for cell in row:
                if cell:
                    cleaned = str(cell).replace('\n', ' ').replace('\\r', ' ')
                    cleaned = ' '.join(cleaned.split())  # Normalize whitespace
                    clean_row.append(cleaned)
                else:
                    clean_row.append('')
            
            raw_name = clean_row[0].strip()
            if not raw_name:
                return None
            
            # Clean register name - remove spaces from line wrapping and extract ID from parentheses
            # Pattern: "XUSBPS_CMD_SUTW_ MASK (SUTW)" -> name="XUSBPS_CMD_SUTW_MASK", id="SUTW"
            name = raw_name.replace(' ', '')  # Remove all spaces from wrapping
            register_id = name  # Default ID is the cleaned name
            
            # Extract ID from parentheses if present
            paren_match = re.search(r'\(([^)]+)\)$', name)
            if paren_match:
                register_id = paren_match.group(1)
                name = re.sub(r'\s*\([^)]+\)$', '', raw_name).replace(' ', '')  # Remove parentheses part
            
            # Parse offset - look for hex address in first few columns
            offset = 0
            for i in range(1, min(4, len(clean_row))):
                addr_str = clean_row[i].strip()
                if addr_str.startswith('0x'):
                    try:
                        offset = int(addr_str, 16)
                        break
                    except ValueError:
                        continue
            
            # Extract description - usually last column or second column
            description = ''
            if len(clean_row) > 2:
                # Try last column first
                desc_candidate = clean_row[-1].strip()
                if len(desc_candidate) > 5 and not desc_candidate.startswith('0x'):
                    description = desc_candidate
                elif len(clean_row) > 2:
                    # Try second column
                    desc_candidate = clean_row[2].strip()
                    if len(desc_candidate) > 5 and not desc_candidate.startswith('0x'):
                        description = desc_candidate
            
            # Extract access type if available
            access = 'rw'  # default
            for col in clean_row:
                col_lower = col.lower().strip()
                if col_lower in ['rw', 'ro', 'wo', 'r/w', 'r/o', 'w/o', 'mixed']:
                    access = col_lower.replace('/', '').replace('mixed', 'rw')
                    break
            
            register = Register(
                name=register_id,  # Use the extracted ID for the register name
                offset=offset,
                size=32,  # Default size
                access=access,
                description=description if description else ""  # Keep full description
            )
            
            return register
            
        except Exception as e:
            print(f"      Error parsing register row {row}: {e}")
            return None
    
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