"""
Robot Framework Library Detector - Determines if a package is a Robot Framework library.
"""

import re
from typing import Dict, Optional


class RFDetector:
    """Detects whether a package is a Robot Framework library."""
    
    def __init__(self):
        """Initialize the detector."""
        # Keywords that indicate Robot Framework usage
        self.rf_keywords = [
            'robotframework',
            'robot framework',
            'robot.api',
            'robot.api.deco',
            'robot.libraries',
            'robot keyword',
            'robot library',
            'ROBOT_LIBRARY_SCOPE',
            'robot.api.decorators',
        ]
        
        # Patterns in package names
        self.name_patterns = [
            r'robotframework[-_]',
            r'rf[-_]',
            r'robot[-_]',
        ]
    
    def detect_from_metadata(self, package_info: Dict) -> bool:
        """
        Detect if a package is a Robot Framework library based on metadata.
        
        Args:
            package_info: Dictionary with package information from PyPI
            
        Returns:
            True if package appears to be an RF library
        """
        if not package_info:
            return False
        
        # Check package name
        name = package_info.get('name', '').lower()
        for pattern in self.name_patterns:
            if re.search(pattern, name):
                return True
        
        # Check description
        description = (package_info.get('description', '') or '').lower()
        summary = (package_info.get('summary', '') or '').lower()
        
        combined_text = f"{description} {summary}"
        
        for keyword in self.rf_keywords:
            if keyword.lower() in combined_text:
                return True
        
        # Check project URLs
        project_urls = package_info.get('project_urls', {})
        for url in project_urls.values():
            if url and any(kw in url.lower() for kw in ['robot', 'rf']):
                return True
        
        # Check homepage
        homepage = (package_info.get('home_page', '') or '').lower()
        if homepage and any(kw in homepage for kw in ['robot', 'rf']):
            return True
        
        return False
    
    def get_confidence_score(self, package_info: Dict) -> float:
        """
        Calculate a confidence score for whether a package is an RF library.
        
        Args:
            package_info: Dictionary with package information
            
        Returns:
            Confidence score between 0.0 and 1.0
        """
        if not package_info:
            return 0.0
        
        score = 0.0
        name = package_info.get('name', '').lower()
        description = (package_info.get('description', '') or '').lower()
        summary = (package_info.get('summary', '') or '').lower()
        combined_text = f"{description} {summary}"
        
        # Name patterns (strong indicator)
        for pattern in self.name_patterns:
            if re.search(pattern, name):
                score += 0.4
                break
        
        # Keywords in description (medium indicator)
        keyword_count = sum(1 for kw in self.rf_keywords if kw.lower() in combined_text)
        score += min(0.3, keyword_count * 0.1)
        
        # Project URLs (weak indicator)
        project_urls = package_info.get('project_urls', {})
        for url in project_urls.values():
            if url and any(kw in url.lower() for kw in ['robot', 'rf']):
                score += 0.1
                break
        
        return min(1.0, score)

