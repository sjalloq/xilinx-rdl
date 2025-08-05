#!/usr/bin/env python3
"""
Concept for parsing Zynq-7000 TRM PDF to extract register definitions
and generate SystemRDL output.
"""

import re
import pymupdf as fitz  # pip install PyMuPDF
import pandas as pd
from dataclasses import dataclass, field
from typing import List, Dict, Optional, Tuple
from pathlib import Path

@dataclass
class BitField:
    name: str
    lsb: int
    msb: int
    access: str
    reset_value: str
    description: str

@dataclass
class Register:
    name: str
    offset: int
    size: int
    access: str
    description: str
    bit_fields: List[BitField] = field(default_factory=list)

@dataclass
class Peripheral:
    name: str
    base_address: int
    description: str
    registers: List[Register] = field(default_factory=list)

class ZynqTRMParser:
    def __init__(self, pdf_path: str):
        self.doc = fitz.open(pdf_path)
        self.peripherals = []
        
        # Improved regex patterns for TRM table detection
        self.register_table_pattern = re.compile(
            r'Table\s+(\d+[-–]\d+)\s*[:\-]?\s*(.+?)(?:Register|Registers)', 
            re.IGNORECASE
        )
        
        # Pattern for table references (e.g., "Table 28-6 summarizes the registers")
        self.table_reference_pattern = re.compile(
            r'Table\s+(\d+[-–]\d+)\s+.*(?:register|summarizes)', 
            re.IGNORECASE
        )
        
        # Pattern for chapter titles
        self.chapter_pattern = re.compile(
            r'Chapter\s+(\d+):\s*(.+?)(?:Controller|Interface|Module)', 
            re.IGNORECASE
        )
        
        # Patterns for register table headers
        self.table_header_patterns = [
            re.compile(r'Bit\s+.*Field\s+Name\s+.*Access\s+.*Reset\s+.*Description', re.IGNORECASE),
            re.compile(r'Bits\s+.*Name\s+.*Access\s+.*Reset\s+.*Description', re.IGNORECASE),
            re.compile(r'Bits\s+.*Field\s+.*Type\s+.*Reset\s+.*Description', re.IGNORECASE),
            re.compile(r'Register\s+Name\s+.*Offset\s+.*Access\s+.*Description', re.IGNORECASE),
            re.compile(r'Offset\s+.*Register\s+Name\s+.*Description', re.IGNORECASE)
        ]
        
        self.offset_pattern = re.compile(r'0x[0-9A-Fa-f]{4,8}')
        self.bit_range_pattern = re.compile(r'(\d+)(?:[:]\s*(\d+))?')
        
        # Memory map patterns for base addresses
        self.base_address_pattern = re.compile(r'(\w+(?:\s+\w+)*)\s+(0x[0-9A-Fa-f]{8})', re.IGNORECASE)
        
    def find_peripheral_chapters(self) -> Dict[str, int]:
        """Find peripheral chapter locations in the PDF."""
        chapters = {}
        
        for page_num in range(min(800, len(self.doc))):  # Search first 800 pages
            page = self.doc[page_num]
            text = page.get_text()
            
            # Look for chapter headers
            chapter_matches = self.chapter_pattern.findall(text)
            for chapter_num, chapter_title in chapter_matches:
                chapters[chapter_title.strip()] = page_num
                print(f"Found Chapter {chapter_num}: {chapter_title} at page {page_num}")
            
            # Also look for specific peripheral names in headers
            lines = text.split('\n')
            for line in lines[:10]:  # Check first 10 lines of each page
                line_clean = line.strip()
                if len(line_clean) > 5:  # Avoid short lines
                    for peripheral in ['UART', 'SPI', 'GPIO', 'I2C', 'Timer', 'USB', 'Ethernet', 'CAN']:
                        if peripheral in line_clean and ('Chapter' in line_clean or 'Controller' in line_clean):
                            if peripheral not in chapters:
                                chapters[peripheral] = page_num
                                print(f"Found {peripheral} content at page {page_num}: {line_clean}")
        
        return chapters
    
    def extract_register_tables(self) -> List[Dict]:
        """Extract register tables from PDF using improved detection."""
        register_tables = []
        
        # First find peripheral chapters
        chapters = self.find_peripheral_chapters()
        
        # Search the entire document with better patterns
        for page_num in range(len(self.doc)):
            page = self.doc[page_num]
            text = page.get_text()
            
            # Look for table references first
            table_refs = self.table_reference_pattern.findall(text)
            for table_id in table_refs:
                print(f"Page {page_num}: Found table reference {table_id}")
            
            # Look for register table headers using improved patterns
            table_matches = self.register_table_pattern.findall(text)
            for table_id, table_desc in table_matches:
                print(f"Page {page_num}: Found register table {table_id}: {table_desc}")
                
                # Extract table data using improved method
                table_data = self._extract_table_from_page(page, table_desc)
                
                register_tables.append({
                    'name': table_desc.strip(),
                    'table_id': table_id,
                    'page': page_num,
                    'table_data': table_data
                })
            
            # Also look for register table headers directly
            for pattern in self.table_header_patterns:
                if pattern.search(text):
                    print(f"Page {page_num}: Found register table header pattern")
                    table_data = self._extract_table_from_page(page, "Register Table")
                    if table_data:  # Only add if we extracted data
                        register_tables.append({
                            'name': 'Register Table',
                            'table_id': f'Page-{page_num}',
                            'page': page_num,
                            'table_data': table_data
                        })
                    break  # Only process first matching pattern per page
                
        return register_tables
    
    def _extract_table_from_page(self, page, reg_name: str) -> List[Dict]:
        """Extract structured table data from a page using improved methods."""
        text = page.get_text()
        lines = text.split('\n')
        
        table_rows = []
        in_table = False
        header_found = False
        table_columns = []
        
        for i, line in enumerate(lines):
            line_stripped = line.strip()
            if not line_stripped:
                continue
                
            # Detect table headers using multiple patterns
            header_match = None
            for pattern in self.table_header_patterns:
                if pattern.search(line):
                    header_match = pattern
                    break
            
            if header_match:
                in_table = True
                header_found = True
                # Extract column names from header
                if 'Bits' in line and 'Name' in line:
                    table_columns = ['bits', 'name', 'access', 'reset', 'description']
                elif 'Offset' in line and 'Register' in line:
                    table_columns = ['offset', 'register_name', 'access', 'description']
                print(f"Found table header: {line_stripped}")
                continue
                
            if in_table and header_found:
                # Try to detect end of table
                if (line_stripped.startswith('Note:') or 
                    line_stripped.startswith('Table ') or
                    'Chapter ' in line_stripped or
                    len(line_stripped) < 10):
                    # Possible end of table
                    if len(table_rows) > 0:  # Only break if we have data
                        break
                
                # Parse table rows with better logic
                if self._looks_like_table_row(line_stripped):
                    row_data = self._parse_table_row(line_stripped, table_columns)
                    if row_data:
                        table_rows.append(row_data)
                        print(f"Extracted row: {row_data}")
                
                # Handle multi-line descriptions
                elif table_rows and not line_stripped.startswith(('0x', '[', 'RW', 'RO', 'WO')):
                    # This might be a continuation of the previous row's description
                    if 'description' in table_rows[-1]:
                        table_rows[-1]['description'] += ' ' + line_stripped
                        
        print(f"Extracted {len(table_rows)} rows from table")
        return table_rows
    
    def _looks_like_table_row(self, line: str) -> bool:
        """Determine if a line looks like a table data row."""
        if not line:
            return False
            
        # Check for common patterns in register table rows
        patterns = [
            r'^\d+[:]\d+',           # Bit range like "31:24"
            r'^\d+\s+\w+',           # Bit number followed by name
            r'^0x[0-9A-Fa-f]+',      # Hex offset
            r'^\[\d+:\d+\]',         # Bit range in brackets
        ]
        
        for pattern in patterns:
            if re.match(pattern, line):
                return True
                
        # Also check if line contains access types
        access_types = ['RW', 'RO', 'WO', 'W1C', 'R/W', 'R/O']
        words = line.split()
        if len(words) >= 3 and any(access in words for access in access_types):
            return True
            
        return False
    
    def _parse_table_row(self, line: str, columns: List[str]) -> Dict:
        """Parse a single table row into structured data."""
        parts = line.split()
        if len(parts) < 3:
            return None
            
        row_data = {}
        
        try:
            if 'bits' in columns:
                # Handle bit field table format
                if ':' in parts[0] or parts[0].isdigit():
                    row_data['bits'] = parts[0]
                    remaining_parts = parts[1:]
                    
                    # Find access type (RW, RO, WO, etc.)
                    access_idx = -1
                    for i, part in enumerate(remaining_parts):
                        if part.upper() in ['RW', 'RO', 'WO', 'W1C', 'R/W', 'R/O']:
                            access_idx = i
                            break
                    
                    if access_idx >= 0:
                        row_data['name'] = ' '.join(remaining_parts[:access_idx]) if access_idx > 0 else 'reserved'
                        row_data['access'] = remaining_parts[access_idx]
                        
                        # Reset value might be next
                        if access_idx + 1 < len(remaining_parts):
                            reset_candidate = remaining_parts[access_idx + 1]
                            if ('0x' in reset_candidate or reset_candidate.isdigit() or 
                                reset_candidate in ['0', '1', '-']):
                                row_data['reset'] = reset_candidate
                                desc_start = access_idx + 2
                            else:
                                row_data['reset'] = '-'
                                desc_start = access_idx + 1
                        else:
                            row_data['reset'] = '-'
                            desc_start = access_idx + 1
                        
                        # Rest is description
                        if desc_start < len(remaining_parts):
                            row_data['description'] = ' '.join(remaining_parts[desc_start:])
                        else:
                            row_data['description'] = ''
            
            elif 'offset' in columns:
                # Handle register table format
                if parts[0].startswith('0x'):
                    row_data['offset'] = parts[0]
                    row_data['register_name'] = parts[1] if len(parts) > 1 else 'unknown'
                    row_data['access'] = parts[2] if len(parts) > 2 else 'RW'
                    row_data['description'] = ' '.join(parts[3:]) if len(parts) > 3 else ''
                    
        except (IndexError, ValueError) as e:
            print(f"Error parsing row '{line}': {e}")
            return None
            
        return row_data if row_data else None
    
    def parse_peripheral_chapters(self) -> List[Peripheral]:
        """Parse individual peripheral chapters for comprehensive data."""
        peripherals = []
        
        # Map of chapter titles to base addresses (would be extracted or hardcoded)
        peripheral_map = {
            'UART Controller': [0xE0000000, 0xE0001000],
            'SPI Controller': [0xE0006000, 0xE0007000], 
            'I2C Controller': [0xE0004000, 0xE0005000],
            'GPIO': [0xE000A000],
            'System Level Control Registers': [0xF8000000],
            # ... more peripherals
        }
        
        for peripheral_name, base_addresses in peripheral_map.items():
            registers = self._extract_peripheral_registers(peripheral_name)
            
            for i, base_addr in enumerate(base_addresses):
                instance_name = f"{peripheral_name.upper().replace(' ', '_')}{i if i > 0 else ''}"
                
                peripheral = Peripheral(
                    name=instance_name,
                    base_address=base_addr,
                    description=peripheral_name,
                    registers=registers
                )
                peripherals.append(peripheral)
                
        return peripherals
    
    def _extract_peripheral_registers(self, peripheral_name: str) -> List[Register]:
        """Extract all registers for a specific peripheral."""
        # Search for peripheral section in PDF
        # Extract register tables
        # Parse bit field definitions
        # This would be the core parsing logic
        
        registers = []
        # Implementation would go here...
        return registers
    
    def generate_systemrdl(self, output_path: str):
        """Generate SystemRDL output from parsed data."""
        
        with open(output_path, 'w') as f:
            f.write('// Generated SystemRDL for Zynq-7000\n')
            f.write('// Based on UG585 Technical Reference Manual\n\n')
            
            # Write address map
            f.write('addrmap zynq7000 {\n')
            f.write('    name = "Zynq-7000 SoC";\n')
            f.write('    desc = "Xilinx Zynq-7000 All Programmable SoC";\n\n')
            
            for peripheral in self.peripherals:
                f.write(f'    {peripheral.name.lower()} @ 0x{peripheral.base_address:08X};\n')
            
            f.write('};\n\n')
            
            # Write peripheral definitions
            for peripheral in self.peripherals:
                self._write_peripheral_rdl(f, peripheral)
    
    def _write_peripheral_rdl(self, f, peripheral: Peripheral):
        """Write SystemRDL for a single peripheral."""
        f.write(f'regfile {peripheral.name.lower()} {{\n')
        f.write(f'    name = "{peripheral.name}";\n')
        f.write(f'    desc = "{peripheral.description}";\n\n')
        
        for register in peripheral.registers:
            f.write(f'    reg {{\n')
            f.write(f'        name = "{register.name}";\n')
            f.write(f'        desc = "{register.description}";\n')
            
            for bit_field in register.bit_fields:
                msb = bit_field.msb if bit_field.msb != bit_field.lsb else bit_field.lsb
                f.write(f'        field {{\n')
                f.write(f'            name = "{bit_field.name}";\n')
                f.write(f'            desc = "{bit_field.description}";\n')
                f.write(f'            sw = {bit_field.access.lower()};\n')
                f.write(f'        }} {bit_field.name}[{msb}:{bit_field.lsb}];\n')
            
            f.write(f'    }} {register.name} @ 0x{register.offset:X};\n\n')
        
        f.write('};\n\n')

    def extract_uart_registers_complete(self, uart_pages: List[int] = [1850, 1851]) -> Dict:
        """Extract complete UART register definitions using table detection."""
        uart_data = {
            'peripheral_name': 'UART Controller (UART)',
            'registers': [],
            'bit_fields': {}
        }
        
        print("=== EXTRACTING UART REGISTERS WITH TABLE DETECTION ===")
        
        # Step 1: Extract register summary tables from both pages
        all_registers = []
        
        for page_num in uart_pages:
            page = self.doc[page_num]
            tables = list(page.find_tables())
            
            print(f"Page {page_num}: Found {len(tables)} tables")
            
            for i, table in enumerate(tables):
                table_data = table.extract()
                
                # Look for register summary table (6 columns with Register Name header)
                if (table_data and len(table_data[0]) == 6 and 
                    'Register Name' in str(table_data[0]) and 'Address' in str(table_data[0])):
                    
                    print(f"  Found register summary table with {len(table_data)} rows")
                    
                    # Add all register rows (skip header)
                    for row in table_data[1:]:
                        if row[0] and row[0].strip():  # Only add non-empty rows
                            register = {
                                'name': row[0].replace('\n', ''),
                                'address': row[1],
                                'width': row[2],
                                'type': row[3],
                                'reset_value': row[4],  
                                'description': row[5].replace('\n', ' ')
                            }
                            all_registers.append(register)
                            print(f"    {register['name']} @ {register['address']}")
        
        uart_data['registers'] = all_registers
        print(f"Total UART registers extracted: {len(all_registers)}")
        
        # Step 2: Extract bit field definitions
        uart_data['bit_fields'] = self._extract_uart_bit_fields()
        
        # Step 3: Extract detailed register descriptions and software names
        uart_data['register_details'] = self._extract_uart_register_details()
        
        return uart_data
    
    def _extract_uart_bit_fields(self) -> Dict[str, List[Dict]]:
        """Extract bit field definitions for UART registers."""
        bit_fields = {}
        
        print("\n=== EXTRACTING UART BIT FIELDS ===")
        
        # Search UART detailed register pages for bit field tables
        for page_num in range(1851, 1870):
            page = self.doc[page_num]
            text = page.get_text()
            
            # Look for register detail headers to identify which register the bit fields belong to
            register_name = self._find_register_name_on_page(text)
            
            # Look for bit field tables
            tables = list(page.find_tables())
            for table in tables:
                table_data = table.extract()
                
                # Check if this is a bit field table
                if (table_data and len(table_data[0]) >= 5 and 
                    'Field Name' in str(table_data[0]) and 'Bits' in str(table_data[0]) and
                    'Type' in str(table_data[0])):
                    
                    # Extract bit fields first, then determine register
                    fields = []
                    inferred_register = None
                    
                    for row in table_data[1:]:
                        if len(row) >= 5 and row[0] and row[0].strip():
                            field_name = row[0].replace('\n', ' ').strip()
                            field = {
                                'name': field_name,
                                'bits': row[1].strip(),
                                'type': row[2].strip(),
                                'reset_value': row[3].strip(),
                                'description': row[4].replace('\n', ' ').strip(),
                                'enums': self._extract_enums_from_description(row[4])
                            }
                            fields.append(field)
                            print(f"    {field['name']} [{field['bits']}] ({field['type']}) = {field['reset_value']}")
                            
                            # Infer register name from field name prefixes
                            if not inferred_register:
                                inferred_register = self._infer_register_from_field_name(field_name)
                    
                    # Use register name from header if found, otherwise use inferred name
                    final_register_name = register_name if register_name else inferred_register
                    
                    print(f"Page {page_num}: Found bit field table for register {final_register_name}")
                    
                    if final_register_name and fields:
                        bit_fields[final_register_name] = fields
                        print(f"    Extracted {len(fields)} bit fields for {final_register_name}")
                    elif fields:
                        print(f"    Found {len(fields)} bit fields but couldn't determine register name")
                    
                    break  # Only process first bit field table per page
        
        return bit_fields
    
    def _infer_register_from_field_name(self, field_name: str) -> str:
        """Infer register name from field name prefix."""
        # Look for patterns like XUARTPS_CR_, XUARTPS_MR_, etc.
        if 'XUARTPS_CR_' in field_name:
            return 'XUARTPS_CR_OFFSET'
        elif 'XUARTPS_MR_' in field_name:
            return 'XUARTPS_MR_OFFSET'
        elif 'XUARTPS_IXR_' in field_name:
            # IXR fields can belong to multiple registers, need more context
            # For now, return None to rely on page headers
            return None
        elif 'XUARTPS_SR_' in field_name:
            return 'XUARTPS_SR_OFFSET'
        elif 'XUARTPS_MODEMSR_' in field_name:
            return 'XUARTPS_MODEMSR_OFFSET'
        elif 'XUARTPS_MODEMCR_' in field_name:
            return 'XUARTPS_MODEMCR_OFFSET'
        else:
            # No clear prefix pattern, return None
            return None
    
    def _extract_uart_register_details(self) -> Dict[str, Dict]:
        """Extract detailed register descriptions and software names for UART registers."""
        register_details = {}
        
        print("\n=== EXTRACTING UART REGISTER DETAILS ===")
        
        # Search UART pages for detailed register information
        for page_num in range(1851, 1870):
            page = self.doc[page_num]
            text = page.get_text()
            lines = text.split('\n')
            
            # Look for register detail sections
            for i, line in enumerate(lines):
                line = line.strip()
                
                # Look for register names in headers like "Register (UART) XUARTPS_CR_OFFSET"
                if 'Register (UART)' in line and 'XUARTPS_' in line:
                    import re
                    reg_match = re.search(r'XUARTPS_\w+_OFFSET', line)
                    if reg_match:
                        reg_name = reg_match.group()
                        
                        # Extract detailed information for this register 
                        details = self._extract_register_detail_info(lines, i, reg_name)
                        if details:
                            register_details[reg_name] = details
                            print(f"Extracted details for {reg_name}: SW name = {details.get('software_name', 'N/A')}")
        
        return register_details
    
    def _extract_register_detail_info(self, lines: List[str], start_idx: int, reg_name: str) -> Dict:
        """Extract detailed information for a specific register."""
        details = {
            'software_name': '',
            'detailed_description': '',
            'access_type': '',
            'reset_value': '',
            'width': '32 bits'
        }
        
        # Look for information in the next 20 lines after the register header
        for i in range(start_idx + 1, min(start_idx + 20, len(lines))):
            line = lines[i].strip()
            
            if not line:
                continue
                
            # Look for Software Name pattern
            if line.startswith('Software Name'):
                # Extract software name from patterns like "Software Name CR" or "Software Name: CR"
                import re
                sw_match = re.search(r'Software Name:?\s+(\w+)', line)
                if sw_match:
                    details['software_name'] = sw_match.group(1).upper()
            
            # Look for Access Type
            elif line.startswith('Access Type'):
                access_match = re.search(r'Access Type:?\s+(\w+)', line)
                if access_match:
                    details['access_type'] = access_match.group(1)
            
            # Look for Reset Value
            elif line.startswith('Reset Value'):
                reset_match = re.search(r'Reset Value:?\s+(0x[0-9A-Fa-f]+)', line)
                if reset_match:
                    details['reset_value'] = reset_match.group(1)
            
            # Look for detailed description (usually starts after "Details")
            elif 'Details' in line and reg_name in line:
                # Start collecting description from next lines
                desc_lines = []
                for j in range(i + 1, min(i + 10, len(lines))):
                    desc_line = lines[j].strip()
                    if desc_line and not desc_line.startswith('Bit') and not desc_line.startswith('Field'):
                        desc_lines.append(desc_line)
                    elif desc_line.startswith('Bit') or desc_line.startswith('Field'):
                        break
                
                if desc_lines:
                    details['detailed_description'] = ' '.join(desc_lines)
                    
            # Stop if we hit another register or table
            elif 'Register (UART)' in line or 'Field Name' in line:
                break
        
        return details
    
    def _find_register_name_on_page(self, text: str) -> str:
        """Find the register name from register detail headers on a page."""
        lines = text.split('\n')
        
        for line in lines:
            # Look for register detail headers with various patterns
            if 'Register (UART)' in line and 'XUARTPS_' in line:
                # Extract register name using regex
                import re 
                match = re.search(r'XUARTPS_\w+_OFFSET', line)
                if match:
                    return match.group()
            
            # Also look for standalone register names in headers
            if line.strip().endswith('_OFFSET') and 'XUARTPS_' in line:
                # Check if this is a clean register name line
                clean_line = line.strip()
                if len(clean_line.split()) == 1:  # Single word
                    return clean_line
            
            # Look for register names in section headers
            if 'XUARTPS_' in line and '_OFFSET' in line:
                import re
                match = re.search(r'XUARTPS_\w+_OFFSET', line)
                if match:
                    return match.group()
        
        return None
    
    def _extract_enums_from_description(self, description: str) -> List[Dict]:
        """Extract enum values from field descriptions."""
        import re
        
        enums = []
        if not description:
            return enums
        
        # Pattern to match "0: description" or "1: description" 
        enum_pattern = re.compile(r'^(\d+):\s*(.+?)(?=\n\d+:|$)', re.MULTILINE)
        matches = enum_pattern.findall(description)
        
        for value, desc in matches:
            enums.append({
                'value': int(value),
                'description': desc.strip()
            })
        
        return enums
    
    def extract_module_summary(self, page_num: int = 830) -> List[Dict]:
        """Extract the Module Summary table to get all 50+ modules."""
        print(f"=== EXTRACTING MODULE SUMMARY FROM PAGE {page_num} ===")
        
        modules = []
        
        # Module Summary might span multiple pages, search around page 830
        for search_page in range(page_num - 2, page_num + 3):
            if search_page < 0 or search_page >= len(self.doc):
                continue
                
            page = self.doc[search_page]
            tables = list(page.find_tables())
            
            for table in tables:
                table_data = table.extract()
                
                # Look for Module Summary table (multiple possible column counts)
                if (table_data and len(table_data[0]) >= 3 and 
                    ('Module Name' in str(table_data[0]) or 'Module' in str(table_data[0])) and 
                    ('Type' in str(table_data[0]) or 'Address' in str(table_data[0]))):
                    
                    print(f"Found Module Summary table on page {search_page} with {len(table_data)} rows")
                    
                    # Extract all module rows (skip header and footer)
                    for row in table_data[1:]:
                        if (row[0] and row[0].strip() and 
                            not row[0].strip().startswith('50') and  # Skip footer row
                            not row[0].strip().startswith('Total') and
                            len(row[0].strip()) > 2):  # Valid module name
                            
                            # Handle different table formats
                            if len(row) >= 4:  # Full format: Name, Type, Count, Address
                                module = {
                                    'name': row[0].replace('\n', ' ').strip(),
                                    'type': row[1].replace('\n', ' ').strip(), 
                                    'register_count': row[2].strip(),
                                    'starting_address': row[3].strip()
                                }
                            elif len(row) >= 3:  # Simplified format: Name, Type, Address
                                module = {
                                    'name': row[0].replace('\n', ' ').strip(),
                                    'type': row[1].replace('\n', ' ').strip(),
                                    'register_count': 'Unknown',
                                    'starting_address': row[2].strip()
                                }
                            else:
                                continue
                                
                            # Clean up module name (handle multi-line names)
                            clean_name = ' '.join(module['name'].split())
                            module['name'] = clean_name
                            
                            # Only add if not already present (avoid duplicates across pages)
                            if not any(m['name'] == module['name'] for m in modules):
                                modules.append(module)
                                print(f"  {module['name']} ({module['type']}) - {module['register_count']} regs @ {module['starting_address']}")
        
        print(f"Total modules extracted: {len(modules)}")
        return modules

    def extract_appendix_a_registers(self, start_page: int = 1850) -> Dict[str, List[Dict]]:
        """Extract register definitions from Appendix A format using enhanced table detection."""
        peripherals = {}
        
        # First get the module summary to understand what's available
        modules = self.extract_module_summary(830)
        
        # Extract UART with full bit field support (our proven method)
        print("\n=== EXTRACTING UART WITH FULL BIT FIELD SUPPORT ===")
        uart_data = self.extract_uart_registers_complete([1850, 1851])
        peripherals['UART Controller (UART)'] = uart_data
        
        # Extract additional peripherals based on module summary
        # Focus on common peripherals first
        priority_peripherals = ['gpio', 'spi', 'i2c', 'can', 'timer', 'ethernet', 'gem']
        
        for module in modules:
            module_type_lower = module['type'].lower()
            module_name_lower = module['name'].lower()
            
            # Skip UART since we already have it with full bit fields
            if 'uart' in module_name_lower:
                continue
                
            # Prioritize important peripherals
            is_priority = any(p in module_type_lower or p in module_name_lower for p in priority_peripherals)
            
            if is_priority or len(peripherals) < 10:  # Extract priority peripherals or first 10
                try:
                    print(f"\n=== ATTEMPTING TO EXTRACT {module['name']} ({module['type']}) ===")
                    module_registers = self.extract_peripheral_registers_generic(module)
                    if module_registers:
                        peripherals[f"{module['name']} ({module['type']})"] = {'registers': module_registers}
                        print(f"Successfully extracted {len(module_registers)} registers from {module['name']}")
                    else:
                        print(f"No registers found for {module['name']}")
                except Exception as e:
                    print(f"Failed to extract {module['name']}: {e}")
        
        return peripherals
    
    def extract_peripheral_registers_generic(self, module: Dict) -> List[Dict]:
        """Extract registers for any peripheral using improved table detection method."""
        module_name = module['name']
        module_type = module['type']
        
        print(f"Searching for {module_name} ({module_type}) in Appendix A...")
        
        # Search for the module section in Appendix A with broader patterns
        registers = []
        found_pages = []
        
        # Search through Appendix A pages (safe range based on document length)
        max_page = len(self.doc) - 1
        search_end = min(1950, max_page)
        
        for page_num in range(1850, search_end):
            if page_num >= len(self.doc):
                break
            page = self.doc[page_num]
            text = page.get_text()
            
            # Look for module header patterns with multiple approaches
            if self._is_module_header_on_page(text, module_name, module_type):
                found_pages.append(page_num)
                print(f"  Found potential {module_name} section on page {page_num}")
        
        # Extract registers from all found pages
        for page_num in found_pages:
            try:
                page_registers = self._extract_registers_from_module_section(page_num, module_name)
                if page_registers:
                    # Merge registers, avoiding duplicates
                    for reg in page_registers:
                        if not any(r['name'] == reg['name'] for r in registers):
                            registers.append(reg)
                    print(f"  Extracted {len(page_registers)} registers from page {page_num}")
            except Exception as e:
                print(f"  Error extracting from page {page_num}: {e}")
                continue
        
        if not registers and found_pages:
            # If we found the module but no register tables, try a different approach
            print(f"  Module found but no register tables detected, trying alternative extraction...")
            try:
                registers = self._extract_registers_alternative_method(found_pages[0], module_name)
            except Exception as e:
                print(f"  Alternative extraction failed: {e}")
                registers = []
            
        return registers
    
    def _is_module_header_on_page(self, text: str, module_name: str, module_type: str) -> bool:
        """Check if page contains the header for a specific module with improved pattern matching."""
        lines = text.split('\n')
        text_lower = text.lower()
        module_name_lower = module_name.lower()
        module_type_lower = module_type.lower() if module_type else ''
        
        # Check for various header patterns
        header_patterns = [
            f"module name: {module_name_lower}",
            f"module name {module_name_lower}",
            f"{module_name_lower} module",
            f"{module_name_lower} controller",
            f"{module_name_lower} ({module_type_lower})",
            module_name_lower,
            # Handle specific peripheral patterns
            f"{module_type_lower} controller" if module_type_lower else '',
            f"{module_type_lower} interface" if module_type_lower else ''
        ]
        
        # Remove empty patterns
        header_patterns = [p for p in header_patterns if p]
        
        # Check if any pattern matches in the text
        for pattern in header_patterns:
            if pattern in text_lower:
                # Additional validation - make sure it's in a header-like context
                for line in lines[:30]:  # Check first 30 lines
                    line_clean = line.strip().lower()
                    if pattern in line_clean and len(line_clean) < 100:  # Avoid long description lines
                        return True
        
        # Special handling for specific module types
        if module_type_lower == 'gpio' and 'gpio' in text_lower:
            return True
        elif module_type_lower == 'can' and 'controller area network' in text_lower:
            return True
        elif module_type_lower == 'gem' and ('ethernet' in text_lower or 'gem' in text_lower):
            return True
            
        return False
    
    def _extract_registers_from_module_section(self, start_page: int, module_name: str) -> List[Dict]:
        """Extract register summary table from a module section."""
        registers = []
        
        # Search up to 10 pages from the start page for register tables (with bounds checking)
        max_search = min(start_page + 10, len(self.doc))
        for page_num in range(start_page, max_search):
            if page_num >= len(self.doc):
                break
            try:
                page = self.doc[page_num]
                tables = list(page.find_tables())
            except Exception as e:
                print(f"  Error accessing page {page_num}: {e}")
                continue
            
            for table in tables:
                table_data = table.extract()
                
                # Look for register summary table (6 columns with Register Name header)
                if (table_data and len(table_data[0]) == 6 and 
                    'Register Name' in str(table_data[0]) and 'Address' in str(table_data[0])):
                    
                    print(f"  Found register summary table with {len(table_data)} rows on page {page_num}")
                    
                    # Extract all register rows (skip header)
                    for row in table_data[1:]:
                        if row[0] and row[0].strip():  # Only add non-empty rows
                            # Clean up register name - remove line breaks and extra whitespace
                            clean_name = row[0].replace('\n', '').replace('\r', '').strip()
                            clean_name = ' '.join(clean_name.split())  # Normalize whitespace
                            
                            register = {
                                'name': clean_name,
                                'address': row[1], 
                                'width': row[2],
                                'type': row[3],
                                'reset_value': row[4],
                                'description': row[5].replace('\n', ' ').replace('\r', ' ').strip()
                            }
                            registers.append(register)
                            print(f"    {register['name']} @ {register['address']}")
        
        return registers
    
    def _is_peripheral_header(self, line: str) -> bool:
        """Check if line is a valid peripheral header."""
        # Must contain "Controller" and parentheses, but not be too long or contain "Register"
        return (
            'Controller' in line and 
            '(' in line and 
            ')' in line and 
            'Register' not in line and
            len(line) < 100 and
            not line.startswith('Register')
        )
    
    def _is_valid_register_name(self, line: str) -> bool:
        """Check if line is a valid register name."""
        # Should be a simple register name ending with _OFFSET
        return (
            line.endswith('_OFFSET') and
            not line.startswith('Register') and
            len(line.split()) == 1 and  # Single word
            len(line) < 50
        )
    
    def _extract_register_details(self, lines: List[str], start_idx: int, page_num: int) -> Dict:
        """Extract register details from lines following a register name."""
        details = {}
        description_parts = []
        
        # Look for address, width, type, reset value in the next few lines
        for i in range(start_idx + 1, min(start_idx + 8, len(lines))):
            line = lines[i].strip()
            
            if not line:  # Skip empty lines
                continue
            
            # Address pattern (0x00000000) - must be exactly 10 chars
            if line.startswith('0x') and len(line) == 10 and 'address' not in details:
                details['address'] = line
            
            # Width pattern (32, 16, etc.) - standalone number
            elif line.isdigit() and int(line) in [8, 16, 32, 64] and 'width' not in details:
                details['width'] = line
            
            # Type pattern (mixed, ro, wo, rw, etc.) - standalone type
            elif line.lower() in ['mixed', 'ro', 'wo', 'rw', 'wtc', 'w1c'] and 'type' not in details:
                details['type'] = line.lower()
            
            # Reset value pattern (0x with hex digits) - different from address
            elif (line.startswith('0x') and len(line) <= 10 and 
                  line != details.get('address') and 'reset_value' not in details):
                details['reset_value'] = line
            
            # Description - collect until we hit another register or known field
            elif (len(line) > 5 and 
                  not line.startswith('0x') and 
                  not line.isdigit() and
                  line.lower() not in ['mixed', 'ro', 'wo', 'rw', 'wtc', 'w1c'] and
                  not line.endswith('_OFFSET')):
                description_parts.append(line)
            
            # Stop if we hit another register name
            elif self._is_valid_register_name(line):
                break
        
        # Combine description parts
        if description_parts:
            details['description'] = ' '.join(description_parts)
        
        # Only return if we have essential info (at least address)
        return details if details.get('address') else None
    
    def generate_summary_report(self, output_path: str):
        """Generate a summary report of extracted information."""
        register_tables = self.extract_register_tables()
        chapters = self.find_peripheral_chapters()
        
        with open(output_path, 'w') as f:
            f.write("# Zynq-7000 TRM Register Extraction Summary\n\n")
            
            f.write("## Peripheral Chapters Found\n")
            for chapter_name, page_num in chapters.items():
                f.write(f"- **{chapter_name}**: Page {page_num}\n")
            
            f.write(f"\n## Register Table References Found ({len(register_tables)})\n")
            for table in register_tables:
                f.write(f"- **{table['name']}** (Table {table.get('table_id', 'N/A')}): Page {table['page']}\n")
                if table['table_data']:
                    f.write(f"  - Extracted {len(table['table_data'])} rows\n")
                    for row in table['table_data'][:3]:  # Show first 3 rows
                        f.write(f"    - {row}\n")
                else:
                    f.write(f"  - No detailed data extracted (likely reference only)\n")
            
            f.write(f"\n## Recommendations\n")
            f.write("Based on the analysis:\n")
            f.write("1. Register tables are referenced but detailed bit-field data is not in tabular format\n")
            f.write("2. Consider manual extraction from specific peripheral chapters\n")
            f.write("3. Focus on chapters: UART (616+), SPI (561+), GPIO (409+), I2C (639+)\n")
            f.write("4. Register details may be embedded in prose or different formatting\n")
        
        print(f"Generated summary report: {output_path}")
    
    def _generate_systemrdl_from_uart(self, uart_data: Dict, output_path: str):
        """Generate complete SystemRDL from UART data including bit fields."""
        with open(output_path, 'w') as f:
            f.write('// Generated SystemRDL for Zynq-7000 UART from Appendix A\n')
            f.write('// Based on UG585 Technical Reference Manual\n')
            f.write('// Complete register and bit field definitions\n\n')
            
            # Write address map
            f.write('addrmap zynq7000_uart {\n')
            f.write('    name = "Zynq-7000 UART Controllers";\n')
            f.write('    desc = "Complete UART register definitions with bit fields";\n\n')
            
            # UART instances
            f.write('    uart0 @ 0xE0000000;\n')
            f.write('    uart1 @ 0xE0001000;\n')
            f.write('};\n\n')
            
            # Write UART regfile definition
            f.write('regfile uart {\n')
            f.write('    name = "UART Controller";\n')  
            f.write('    desc = "Universal Asynchronous Receiver Transmitter";\n\n')
            
            # Write each register with complete bit field definitions
            registers = uart_data.get('registers', [])
            bit_fields = uart_data.get('bit_fields', {})
            
            for register in registers:
                reg_name = register['name']
                reg_addr = register['address']
                reg_desc = register['description']
                reg_type = register['type']
                
                # Clean register name for SystemRDL
                clean_reg_name = reg_name.replace('_OFFSET', '').replace('XUARTPS_', '').lower()
                if clean_reg_name.endswith('_reg0'):
                    clean_reg_name = clean_reg_name.replace('_reg0', '_reg')
                
                f.write(f'    reg {{\n')
                f.write(f'        name = "{reg_name}";\n')
                f.write(f'        desc = "{reg_desc}";\n')
                
                # Add bit field definitions if available
                if reg_name in bit_fields:
                    fields = bit_fields[reg_name]
                    f.write(f'        // {len(fields)} bit fields defined\n')
                    
                    for field in fields:
                        field_name = self._clean_field_name(field['name'])
                        field_bits = field['bits']
                        field_type = field['type']
                        field_desc = field['description'][:60] + '...' if len(field['description']) > 60 else field['description']
                        
                        # Parse bit range
                        bit_range = self._parse_bit_range(field_bits)
                        
                        f.write(f'        field {{\n')
                        f.write(f'            name = "{field_name}";\n')
                        f.write(f'            desc = "{field_desc}";\n')
                        f.write(f'            sw = {self._convert_access_type(field_type)};\n')
                        
                        # Add enum if available
                        if field['enums']:
                            f.write(f'            // Enum values:\n')
                            for enum in field['enums']:
                                f.write(f'            //   {enum["value"]}: {enum["description"][:40]}...\n')
                        
                        f.write(f'        }} {field_name}{bit_range};\n')
                    
                else:
                    f.write(f'        // No bit field details extracted\n')
                
                f.write(f'    }} {clean_reg_name} @ {reg_addr};\n\n')
            
            f.write('};\n\n')
        
        print(f"Generated complete UART SystemRDL: {output_path}")
    
    def _clean_field_name(self, field_name: str, bit_range: str = '') -> str:
        """Clean field name for SystemRDL compatibility."""
        # Remove prefixes and clean up
        name = field_name.replace('XUARTPS_CR_', '').replace('XUARTPS_MR_', '').replace('XUARTPS_', '')
        
        # Extract name from parentheses if present
        if '(' in name and ')' in name:
            import re
            match = re.search(r'\(([^)]+)\)', name)
            if match:
                name = match.group(1)
        
        # Keep uppercase for SVD compatibility, but handle special cases
        name = name.replace(' ', '_')
        
        # Convert to uppercase if not already (preserve SVD naming conventions)
        if name.lower() == 'reserved':
            # Make reserved fields unique by appending bit range
            if bit_range:
                # Extract the bit position for unique naming
                if ':' in bit_range:
                    high_bit = bit_range.split(':')[0]
                    return f'reserved_{high_bit}'
                else:
                    return f'reserved_{bit_range}'
            return 'reserved'  # Keep reserved lowercase as it's ignored by SVD
        else:
            return name.upper()
    
    def _clean_description_for_systemrdl(self, description: str) -> str:
        """Clean field description for SystemRDL compatibility."""
        if not description:
            return ""
        
        # Replace newlines with spaces (already done in extraction, but ensure it's clean)
        clean_desc = description.replace('\n', ' ').replace('\r', ' ')
        
        # Normalize whitespace - replace multiple spaces with single space
        clean_desc = ' '.join(clean_desc.split())
        
        # Escape double quotes that could break SystemRDL syntax
        clean_desc = clean_desc.replace('"', '\\"')
        
        # Remove any trailing/leading whitespace
        clean_desc = clean_desc.strip()
        
        return clean_desc
    
    def _parse_bit_range(self, bits: str) -> str:
        """Parse bit range into SystemRDL format."""
        if ':' in bits:
            return f'[{bits}]'
        else:
            return f'[{bits}:{bits}]'
    
    def _convert_access_type(self, access_type: str) -> str:
        """Convert TRM access type to SystemRDL access type."""
        access_map = {
            'rw': 'rw',
            'ro': 'r',
            'wo': 'w', 
            'wtc': 'rw',  # Write to clear - treat as rw
            'mixed': 'rw'
        }
        return access_map.get(access_type.lower(), 'rw')
    
    def _generate_systemrdl_from_appendix(self, appendix_registers: Dict[str, List[Dict]], output_path: str):
        """Generate SystemRDL from Appendix A extracted data."""
        with open(output_path, 'w') as f:
            f.write('// Generated SystemRDL for Zynq-7000 from Appendix A\n')
            f.write('// Based on UG585 Technical Reference Manual\n')
            f.write('// Multiple peripheral register definitions\n\n')
            
            # Write regfile definitions first (required before addrmap in SystemRDL)
            for peripheral_name, registers in appendix_registers.items():
                if registers:  # Only add if we have registers
                    if 'UART Controller (UART)' == peripheral_name:
                        # Use enhanced UART generation with bit fields
                        uart_data = self.extract_uart_registers_complete([1850, 1851])
                        self._write_uart_regfile_to_stream(f, uart_data)
                    else:
                        # Use basic generation for other peripherals
                        self._write_basic_regfile_to_stream(f, peripheral_name, registers)
            
            # Write address map after regfile definitions
            f.write('addrmap zynq7000_complete {\n')
            f.write('    name = "Zynq-7000 Complete SoC";\n')
            f.write('    desc = "Complete register definitions extracted from Appendix A";\n\n')
            
            # Write instances for each peripheral  
            for peripheral_name, registers in appendix_registers.items():
                if registers:  # Only add if we have registers
                    if 'UART Controller (UART)' == peripheral_name:
                        # Use proper UART instance names from TRM
                        f.write(f'    UART UART0 @ 0xE0000000;\n')
                        f.write(f'    UART UART1 @ 0xE0001000;\n')
                    else:
                        clean_name = self._clean_peripheral_name(peripheral_name)
                        base_addr = self._get_peripheral_base_address(peripheral_name)
                        f.write(f'    {clean_name} {clean_name}_inst @ {base_addr};\n')
            
            f.write('};\n')
        
        print(f"Generated complete SystemRDL from Appendix A: {output_path}")
    
    def _clean_peripheral_name(self, name: str) -> str:
        """Clean peripheral name for SystemRDL instance names."""
        clean = name.lower().replace(' ', '_').replace('(', '').replace(')', '')
        clean = clean.replace('controller', 'ctrl').replace('interface', 'intf')
        # Remove extra words to make cleaner names
        clean = clean.replace('_uart', '').replace('_spi', '').replace('_i2c', '')
        return clean
    
    def _get_peripheral_base_address(self, name: str) -> str:
        """Get base address for a peripheral (hardcoded for now)."""
        addr_map = {
            'UART Controller (UART)': '0xE0000000',
            'SPI Controller (SPI)': '0xE0006000', 
            'I2C Controller (I2C)': '0xE0004000',
            'GPIO': '0xE000A000',
            'Timer Controller (TTC)': '0xF8001000'
        }
        return addr_map.get(name, '0x00000000')
    
    def _write_uart_regfile_to_stream(self, f, uart_data: Dict):
        """Write UART regfile with bit fields to file stream."""
        f.write('regfile UART {\n')
        f.write('    name = "UART Controller";\n')  
        f.write('    desc = "Universal Asynchronous Receiver Transmitter (UART) - provides full-duplex serial communication with configurable baud rates, data formats, and flow control";\n\n')
        
        registers = uart_data.get('registers', [])
        bit_fields = uart_data.get('bit_fields', {})
        register_details = uart_data.get('register_details', {})
        
        for register in registers:
            reg_name = register['name']
            reg_addr = register['address']
            reg_desc = register['description']
            
            # Use software name if available, otherwise clean up the full name
            if reg_name in register_details and register_details[reg_name].get('software_name'):
                clean_reg_name = register_details[reg_name]['software_name']  # Keep original case
            else:
                clean_reg_name = reg_name.replace('_OFFSET', '').replace('XUARTPS_', '')  # Keep uppercase
                if clean_reg_name.endswith('_REG0'):
                    clean_reg_name = clean_reg_name.replace('_REG0', '_REG')
            
            # Use detailed description if available, otherwise use basic description
            if reg_name in register_details and register_details[reg_name].get('detailed_description'):
                clean_desc = register_details[reg_name]['detailed_description']
            else:
                clean_desc = reg_desc.replace('\n', ' ').replace('\r', ' ')
                clean_desc = ' '.join(clean_desc.split())  # Remove extra whitespace
            
            # Limit description length for readability
            if len(clean_desc) > 120:
                clean_desc = clean_desc[:120] + '...'
            
            f.write(f'    reg {{\n')
            f.write(f'        name = "{reg_name}";\n')
            f.write(f'        desc = "{clean_desc}";\n')
            
            # Add bit field definitions if available
            if reg_name in bit_fields:
                fields = bit_fields[reg_name]
                f.write(f'        // {len(fields)} bit fields defined\n')
                
                for field in fields:
                    field_bits = field['bits']
                    field_name = self._clean_field_name(field['name'], field_bits)
                    field_type = field['type']
                    # Use full description with proper cleanup for SystemRDL
                    field_desc = self._clean_description_for_systemrdl(field['description'])
                    
                    bit_range = self._parse_bit_range(field_bits)
                    
                    f.write(f'        field {{\n')
                    f.write(f'            name = "{field_name}";\n')
                    f.write(f'            desc = "{field_desc}";\n')
                    f.write(f'            sw = {self._convert_access_type(field_type)};\n')
                    f.write(f'        }} {field_name}{bit_range};\n')
            else:
                f.write(f'        // No bit field details extracted - using default field\n')
                f.write(f'        field {{\n')
                f.write(f'            name = "data";\n')
                f.write(f'            desc = "Register data";\n')
                f.write(f'            sw = rw;\n')
                f.write(f'        }} data[31:0];\n')
            
            f.write(f'    }} {clean_reg_name} @ {reg_addr};\n\n')
        
        f.write('};\n\n')
    
    def _write_basic_regfile_to_stream(self, f, peripheral_name: str, registers: List[Dict]):
        """Write basic regfile without bit fields to file stream."""
        clean_name = self._clean_peripheral_name(peripheral_name)
        
        f.write(f'regfile {clean_name} {{\n')
        f.write(f'    name = "{peripheral_name}";\n')
        f.write(f'    desc = "{peripheral_name} register definitions";\n\n')
        
        for register in registers:
            # Handle case where register might be a string instead of dict
            if isinstance(register, str):
                reg_name = register
                reg_addr = '0x00000000'
                reg_desc = 'Register description'
            elif isinstance(register, dict):
                reg_name = register.get('name', 'Unknown')
                reg_addr = register.get('address', '0x00000000')
                reg_desc = register.get('description', 'Register description')
                # Clean up description - remove newlines and limit length
                reg_desc = reg_desc.replace('\n', ' ').replace('\r', ' ')
                reg_desc = ' '.join(reg_desc.split())  # Remove extra whitespace
                if len(reg_desc) > 80:
                    reg_desc = reg_desc[:80] + '...'
            else:
                print(f"Warning: Unexpected register type {type(register)}: {register}")
                continue
            
            # Clean register name for SystemRDL - make it a valid identifier
            clean_reg_name = reg_name.lower().replace('_offset', '').replace('_reg', '')
            clean_reg_name = clean_reg_name.replace(' ', '_').replace('-', '_')
            # Remove any invalid characters and ensure it starts with letter
            import re
            clean_reg_name = re.sub(r'[^a-zA-Z0-9_]', '_', clean_reg_name)
            if clean_reg_name and clean_reg_name[0].isdigit():
                clean_reg_name = 'reg_' + clean_reg_name
            elif not clean_reg_name:
                clean_reg_name = 'unknown_reg'
            
            # Ensure address is in correct format
            if not reg_addr.startswith('0x'):
                if reg_addr.isdigit():
                    reg_addr = f'0x{int(reg_addr):08X}'
                else:
                    reg_addr = '0x00000000'
            
            f.write(f'    reg {{\n')
            f.write(f'        name = "{reg_name}";\n')
            f.write(f'        desc = "{reg_desc}";\n')
            f.write(f'        // Default field for registers without bit field details\n')
            f.write(f'        field {{\n')
            f.write(f'            name = "data";\n')
            f.write(f'            desc = "Register data";\n') 
            f.write(f'            sw = rw;\n')
            f.write(f'        }} data[31:0];\n')
            f.write(f'    }} {clean_reg_name} @ {reg_addr};\n\n')
        
        f.write('};\n\n')

def main():
    # Example usage
    parser = ZynqTRMParser("ug585-zynq-7000-trm.pdf")
    
    # Extract from Appendix A
    print("Extracting register definitions from Appendix A...")
    appendix_registers = parser.extract_appendix_a_registers(1850)
    
    print(f"\nFound {len(appendix_registers)} peripherals in Appendix A:")
    for peripheral_name, peripheral_data in appendix_registers.items():
        if isinstance(peripheral_data, dict) and 'registers' in peripheral_data:
            registers = peripheral_data['registers']
            print(f"- {peripheral_name}: {len(registers)} registers")
            
            # Show first few registers for each peripheral
            if len(registers) > 0:
                print(f"  First few registers:")
                for reg in registers[:3]:
                    if isinstance(reg, dict):
                        reg_name = reg.get('name', 'Unknown')
                        reg_addr = reg.get('address', 'N/A')
                        reg_desc = reg.get('description', 'No description')
                        print(f"    {reg_name}: {reg_addr} ({reg_desc[:40]}...)")
    
    # Generate SystemRDL from Appendix A data
    if appendix_registers:
        parser._generate_systemrdl_from_appendix(appendix_registers, "zynq7000_appendix.rdl")
        print("Generated zynq7000_appendix.rdl from Appendix A data")

if __name__ == "__main__":
    main()