#!/usr/bin/env python3
"""
Multi-Source Patent Full-Text Downloader

Downloads full-text patents from multiple sources:
- EPO Open Patent Services (OPS) API - for EP and worldwide data
- USPTO APIs - for US patents
- Google Patents - for CN, JP, KR and fallback

Supports: EP, US, CN, JP, KR, DE, FR, GB, WO and more
"""

import os
import re
import time
import base64
import html
import xml.etree.ElementTree as ET
from datetime import datetime
from typing import Optional, Dict, Any, List

import requests
import structlog

logger = structlog.get_logger(__name__)


class EPOClient:
    """Client for EPO Open Patent Services API."""

    AUTH_URL = "https://ops.epo.org/3.2/auth/accesstoken"
    BASE_URL = "https://ops.epo.org/3.2/rest-services"

    SUPPORTED_LANGUAGES = ['en', 'de', 'fr']

    def __init__(self, consumer_key: str, consumer_secret: str):
        self.consumer_key = consumer_key
        self.consumer_secret = consumer_secret
        self.access_token = None
        self.token_type = None
        self.session = requests.Session()

    def authenticate(self) -> bool:
        credentials = f"{self.consumer_key}:{self.consumer_secret}"
        encoded_credentials = base64.b64encode(credentials.encode()).decode()

        headers = {
            "Authorization": f"Basic {encoded_credentials}",
            "Content-Type": "application/x-www-form-urlencoded"
        }

        data = {"grant_type": "client_credentials"}

        try:
            response = self.session.post(self.AUTH_URL, headers=headers, data=data, timeout=30)
            response.raise_for_status()

            token_data = response.json()
            self.access_token = token_data.get("access_token")
            self.token_type = token_data.get("token_type", "Bearer")

            logger.info("EPO authentication successful", expires_in=token_data.get('expires_in'))
            return True

        except requests.exceptions.RequestException as e:
            logger.error("EPO authentication failed", error=str(e))
            return False

    def _get_headers(self, accept: str = "application/xml") -> dict:
        return {
            "Authorization": f"{self.token_type} {self.access_token}",
            "Accept": accept
        }

    def _make_request(self, url: str, retries: int = 3) -> Optional[str]:
        for attempt in range(retries):
            try:
                response = self.session.get(url, headers=self._get_headers(), timeout=30)
                if response.status_code == 403:
                    time.sleep(2 ** attempt)
                    continue
                response.raise_for_status()
                return response.text
            except requests.exceptions.HTTPError as e:
                if e.response.status_code == 404:
                    return None
                if attempt < retries - 1:
                    time.sleep(1)
                    continue
                raise
            except requests.exceptions.RequestException:
                if attempt < retries - 1:
                    time.sleep(1)
                    continue
                raise
        return None

    def get_biblio(self, patent_number: str, doc_type: str = "publication") -> Dict[str, Any]:
        if not self.access_token:
            return {}

        patent_number = patent_number.strip().upper().replace(" ", "")
        url = f"{self.BASE_URL}/published-data/{doc_type}/epodoc/{patent_number}/biblio"
        xml_text = self._make_request(url)

        if not xml_text:
            pn_without_kind = re.sub(r'[A-Z]\d*$', '', patent_number)
            if pn_without_kind != patent_number:
                url = f"{self.BASE_URL}/published-data/{doc_type}/epodoc/{pn_without_kind}/biblio"
                xml_text = self._make_request(url)

        if not xml_text:
            return {}

        return self._parse_biblio_xml(xml_text)

    def get_description(self, patent_number: str, doc_type: str = "publication", prefer_english: bool = True) -> Dict[str, Any]:
        if not self.access_token:
            return {"paragraphs": [], "original_language": None}

        patent_number = patent_number.strip().upper().replace(" ", "")
        base_url = f"{self.BASE_URL}/published-data/{doc_type}/epodoc/{patent_number}/description"

        if prefer_english:
            for lang in ['en', 'de', 'fr']:
                url = f"{base_url}?lng={lang}"
                xml_text = self._make_request(url)
                if xml_text:
                    result = self._parse_description_xml(xml_text)
                    if result.get('paragraphs'):
                        result['original_language'] = lang
                        return result

        xml_text = self._make_request(base_url)
        if not xml_text:
            return {"paragraphs": [], "original_language": None}

        return self._parse_description_xml(xml_text)

    def get_claims(self, patent_number: str, doc_type: str = "publication", prefer_english: bool = True) -> Dict[str, Any]:
        if not self.access_token:
            return {"claims": [], "original_language": None}

        patent_number = patent_number.strip().upper().replace(" ", "")
        base_url = f"{self.BASE_URL}/published-data/{doc_type}/epodoc/{patent_number}/claims"

        if prefer_english:
            for lang in ['en', 'de', 'fr']:
                url = f"{base_url}?lng={lang}"
                xml_text = self._make_request(url)
                if xml_text:
                    result = self._parse_claims_xml(xml_text)
                    if result.get('claims'):
                        result['original_language'] = lang
                        return result

        xml_text = self._make_request(base_url)
        if not xml_text:
            return {"claims": [], "original_language": None}

        return self._parse_claims_xml(xml_text)

    def _parse_claims_xml(self, xml_text: str) -> Dict[str, Any]:
        try:
            root = ET.fromstring(xml_text)
        except ET.ParseError:
            return {"claims": [], "original_language": None}

        result = {'claims': [], 'original_language': None}

        for elem in root.iter():
            lang = elem.attrib.get('lang') or elem.attrib.get('{http://www.w3.org/XML/1998/namespace}lang')
            if lang:
                result['original_language'] = lang
                break

        for elem in root.iter():
            tag = elem.tag.split('}')[-1] if '}' in elem.tag else elem.tag

            if tag == 'claim':
                claim_text = ' '.join(elem.itertext()).strip()
                claim_num = elem.attrib.get('num', '')
                if claim_text:
                    result['claims'].append({'number': claim_num, 'text': claim_text})
            elif tag == 'claim-text':
                text = ' '.join(elem.itertext()).strip()
                if text and not any(c['text'] == text for c in result['claims']):
                    result['claims'].append({'number': str(len(result['claims']) + 1), 'text': text})

        return result

    def _parse_description_xml(self, xml_text: str) -> Dict[str, Any]:
        try:
            root = ET.fromstring(xml_text)
        except ET.ParseError:
            return {"paragraphs": [], "original_language": None}

        result = {'paragraphs': [], 'original_language': None, 'title': None}

        for elem in root.iter():
            lang = elem.attrib.get('lang') or elem.attrib.get('{http://www.w3.org/XML/1998/namespace}lang')
            if lang:
                result['original_language'] = lang
                break

        para_num = 0
        for elem in root.iter():
            tag = elem.tag.split('}')[-1] if '}' in elem.tag else elem.tag

            if tag == 'p':
                para_num += 1
                full_text = ' '.join(elem.itertext()).strip()
                if full_text:
                    result['paragraphs'].append({
                        'number': elem.attrib.get('num', str(para_num)),
                        'text': full_text
                    })
            elif tag == 'invention-title':
                result['title'] = elem.text.strip() if elem.text else None

        return result

    def _parse_biblio_xml(self, xml_text: str) -> Dict[str, Any]:
        try:
            root = ET.fromstring(xml_text)
        except ET.ParseError:
            return {}

        result = {
            'titles': [],
            'applicants': [],
            'inventors': [],
            'abstract': None,
            'abstract_language': None,
            'abstracts': [],
            'ipc_classifications': [],
            'cpc_classifications': [],
        }

        for elem in root.iter():
            tag = elem.tag.split('}')[-1] if '}' in elem.tag else elem.tag

            if tag == 'invention-title':
                lang = elem.attrib.get('lang', 'unknown')
                if elem.text:
                    result['titles'].append({'language': lang, 'title': elem.text.strip()})
            elif tag == 'applicant':
                name_elem = elem.find('.//{http://www.epo.org/exchange}name')
                if name_elem is not None and name_elem.text:
                    result['applicants'].append(name_elem.text.strip())
                else:
                    text = ''.join(elem.itertext()).strip()
                    if text and text not in result['applicants']:
                        result['applicants'].append(text)
            elif tag == 'inventor':
                name_elem = elem.find('.//{http://www.epo.org/exchange}name')
                if name_elem is not None and name_elem.text:
                    result['inventors'].append(name_elem.text.strip())
                else:
                    text = ''.join(elem.itertext()).strip()
                    if text and text not in result['inventors']:
                        result['inventors'].append(text)
            elif tag == 'abstract':
                lang = elem.attrib.get('lang', 'unknown')
                text = ' '.join(elem.itertext()).strip()
                if text:
                    result['abstracts'].append({'language': lang, 'text': text})
                    if lang == 'en' or not result['abstract']:
                        result['abstract'] = text
                        result['abstract_language'] = lang
            elif tag == 'classification-ipcr':
                text = ''.join(elem.itertext()).strip()
                if text:
                    result['ipc_classifications'].append(text)

        result['applicants'] = list(dict.fromkeys(filter(None, result['applicants'])))
        result['inventors'] = list(dict.fromkeys(filter(None, result['inventors'])))

        return result


class USPTOClient:
    """Client for USPTO Patent Data APIs."""

    PATENTSVIEW_API = "https://api.patentsview.org/patents/query"

    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'PatentDownloader/1.0 (Research Tool)',
            'Accept': 'application/json'
        })

    def get_patent_claims(self, patent_number: str) -> Dict[str, Any]:
        clean_number = re.sub(r'[^0-9]', '', patent_number.upper().replace('US', ''))

        result = {'claims': [], 'source': 'USPTO-PatentsView'}

        try:
            query = {
                "q": {"patent_number": clean_number},
                "f": ["patent_number", "patent_title", "patent_abstract", "claims"]
            }
            response = self.session.post(self.PATENTSVIEW_API, json=query, timeout=30)
            if response.status_code == 200:
                data = response.json()
                if data.get('patents') and len(data['patents']) > 0:
                    patent = data['patents'][0]
                    if patent.get('claims'):
                        for claim in patent['claims']:
                            result['claims'].append({
                                'number': str(claim.get('claim_number', '')),
                                'text': claim.get('claim_text', '')
                            })
                    if patent.get('patent_abstract'):
                        result['abstract'] = patent['patent_abstract']
                    if patent.get('patent_title'):
                        result['title'] = patent['patent_title']
        except Exception as e:
            logger.warning("USPTO PatentsView error", error=str(e))

        return result

    def get_full_text_from_patft(self, patent_number: str) -> Dict[str, Any]:
        clean_number = re.sub(r'[^0-9]', '', patent_number.upper().replace('US', ''))

        result = {'description_paragraphs': [], 'claims': [], 'source': 'USPTO-PatFT'}

        url = f"https://patft.uspto.gov/netacgi/nph-Parser?Sect1=PTO1&Sect2=HITOFF&p=1&u=/netahtml/PTO/srchnum.html&r=1&f=G&l=50&d=PALL&s1={clean_number}.PN."

        try:
            response = self.session.get(url, timeout=30)
            if response.status_code == 200:
                html_content = response.text

                claims_match = re.search(
                    r'<CENTER><B>Claims</B></CENTER>(.*?)(?:<CENTER><B>|<HR>)',
                    html_content, re.DOTALL | re.IGNORECASE
                )
                if claims_match:
                    claims_html = claims_match.group(1)
                    claims_text = re.sub(r'<[^>]+>', ' ', claims_html)
                    claims_text = html.unescape(claims_text)
                    claims_text = re.sub(r'\s+', ' ', claims_text).strip()

                    claim_pattern = re.compile(r'(\d+)\.\s+')
                    parts = claim_pattern.split(claims_text)

                    i = 1
                    while i < len(parts) - 1:
                        claim_num = parts[i]
                        claim_text = parts[i + 1].strip()
                        if claim_text:
                            result['claims'].append({'number': claim_num, 'text': claim_text})
                        i += 2

                desc_match = re.search(
                    r'<CENTER><B>Description</B></CENTER>(.*?)<CENTER><B>Claims</B></CENTER>',
                    html_content, re.DOTALL | re.IGNORECASE
                )
                if desc_match:
                    desc_html = desc_match.group(1)
                    desc_text = re.sub(r'<[^>]+>', '\n', desc_html)
                    desc_text = html.unescape(desc_text)
                    paragraphs = [p.strip() for p in desc_text.split('\n') if p.strip() and len(p.strip()) > 30]

                    for i, para in enumerate(paragraphs, 1):
                        result['description_paragraphs'].append({'number': str(i), 'text': para})

        except Exception as e:
            logger.warning("USPTO PatFT error", error=str(e))

        return result


class GooglePatentsClient:
    """Client for Google Patents."""

    BASE_URL = "https://patents.google.com/patent"

    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
            'Accept': 'text/html,application/xhtml+xml',
            'Accept-Language': 'en-US,en;q=0.5',
        })
        self.last_request_time = 0
        self.min_request_interval = 2

    def _rate_limit(self):
        elapsed = time.time() - self.last_request_time
        if elapsed < self.min_request_interval:
            time.sleep(self.min_request_interval - elapsed)
        self.last_request_time = time.time()

    def _normalize_patent_number(self, patent_number: str) -> str:
        pn = patent_number.strip().upper().replace(" ", "").replace("-", "")
        if pn.startswith('JP'):
            match = re.match(r'JP0*(\d+)([A-Z]\d*)?$', pn)
            if match:
                number = match.group(1)
                suffix = match.group(2) or ''
                return f'JP{number}{suffix}'
        return pn

    def get_patent_data(self, patent_number: str, target_lang: str = 'en') -> Dict[str, Any]:
        self._rate_limit()

        normalized = self._normalize_patent_number(patent_number)

        result = {
            'title': None,
            'abstract': None,
            'description_paragraphs': [],
            'claims': [],
            'source': 'Google-Patents',
            'original_language': None,
            'translated': False
        }

        url = f"{self.BASE_URL}/{normalized}/{target_lang}"

        try:
            response = self.session.get(url, timeout=30)

            if response.status_code == 200:
                response.encoding = 'utf-8'
                html_content = response.text

                # Extract title
                title_match = re.search(r'<meta name="DC.title" content="([^"]+)"', html_content)
                if title_match:
                    result['title'] = html.unescape(title_match.group(1))

                # Extract abstract
                abstract_match = re.search(
                    r'<section itemprop="abstract"[^>]*>(.*?)</section>',
                    html_content, re.DOTALL
                )
                if abstract_match:
                    abstract_html = abstract_match.group(1)
                    abstract_text = re.sub(r'<[^>]+>', ' ', abstract_html)
                    abstract_text = html.unescape(abstract_text)
                    abstract_text = re.sub(r'\s+', ' ', abstract_text).strip()
                    result['abstract'] = abstract_text

                # Extract description
                desc_match = re.search(
                    r'<section itemprop="description"[^>]*>(.*?)</section>',
                    html_content, re.DOTALL
                )
                if desc_match:
                    desc_html = desc_match.group(1)

                    para_matches = re.findall(
                        r'<div[^>]*class="description-paragraph"[^>]*>(.*?)</div>',
                        desc_html, re.DOTALL
                    )

                    if not para_matches:
                        para_matches = re.findall(r'<p[^>]*>(.*?)</p>', desc_html, re.DOTALL)

                    for i, para_html in enumerate(para_matches, 1):
                        para_text = re.sub(r'<[^>]+>', ' ', para_html)
                        para_text = html.unescape(para_text)
                        para_text = re.sub(r'\s+', ' ', para_text).strip()

                        if para_text and len(para_text) > 20:
                            result['description_paragraphs'].append({
                                'number': str(i),
                                'text': para_text
                            })

                # Extract claims
                claims_match = re.search(
                    r'<section itemprop="claims"[^>]*>(.*?)</section>',
                    html_content, re.DOTALL
                )
                if claims_match:
                    claims_html = claims_match.group(1)

                    # Try multiple claim formats
                    claim_patterns = [
                        r'<div[^>]*id="CLM-(\d+)"[^>]*num="(\d+)"[^>]*class="claim"[^>]*>(.*?)</div>\s*</div>',
                        r'<div[^>]*num="(\d+)"[^>]*class="claim"[^>]*>(.*?)</div>',
                        r'<claim[^>]*num="(\d+)"[^>]*>(.*?)</claim>',
                    ]

                    for pattern in claim_patterns:
                        matches = re.findall(pattern, claims_html, re.DOTALL)
                        if matches:
                            for match in matches:
                                if len(match) == 3:
                                    claim_num = match[1]
                                    claim_html = match[2]
                                else:
                                    claim_num = match[0]
                                    claim_html = match[1]

                                claim_text = re.sub(r'<[^>]+>', ' ', claim_html)
                                claim_text = html.unescape(claim_text)
                                claim_text = re.sub(r'\s+', ' ', claim_text).strip()

                                if claim_text:
                                    result['claims'].append({
                                        'number': claim_num.lstrip('0') or '1',
                                        'text': claim_text
                                    })
                            break

                # Detect original language
                lang_match = re.search(r'<meta name="DC.language" content="([^"]+)"', html_content)
                if lang_match:
                    result['original_language'] = lang_match.group(1)

                if 'Translated from' in html_content:
                    result['translated'] = True

        except Exception as e:
            logger.warning("Google Patents error", error=str(e))

        return result


def detect_patent_office(patent_number: str) -> str:
    """Detect which patent office issued the patent."""
    pn = patent_number.strip().upper().replace(" ", "")

    if pn.startswith('EP'):
        return 'EP'
    elif pn.startswith('US') or (pn.isdigit() and len(pn) >= 7):
        return 'US'
    elif pn.startswith('CN'):
        return 'CN'
    elif pn.startswith('JP'):
        return 'JP'
    elif pn.startswith('KR'):
        return 'KR'
    elif pn.startswith('WO'):
        return 'WO'
    elif pn.startswith('DE'):
        return 'DE'
    elif pn.startswith('FR'):
        return 'FR'
    elif pn.startswith('GB'):
        return 'GB'
    else:
        return 'UNKNOWN'


class PatentDownloader:
    """
    Multi-source patent downloader.

    Combines EPO OPS, USPTO, and Google Patents APIs.
    """

    def __init__(
        self,
        epo_consumer_key: Optional[str] = None,
        epo_consumer_secret: Optional[str] = None,
    ):
        self.epo_key = epo_consumer_key or os.getenv('EPO_CONSUMER_KEY')
        self.epo_secret = epo_consumer_secret or os.getenv('EPO_CONSUMER_SECRET')

        self.epo_client = None
        self.uspto_client = USPTOClient()
        self.google_client = GooglePatentsClient()

        # Initialize EPO client if credentials available
        if self.epo_key and self.epo_secret:
            self.epo_client = EPOClient(self.epo_key, self.epo_secret)
            self.epo_client.authenticate()

    async def download(self, patent_number: str, target_language: str = "en") -> Dict[str, Any]:
        """
        Download full patent data from multiple sources.

        Args:
            patent_number: Patent number (e.g., US11199850B2, EP3048840B1)
            target_language: Target language for translation (default: en)

        Returns:
            Dict with patent data including title, abstract, claims, description
        """
        logger.info("Downloading patent", patent_number=patent_number)

        patent_office = detect_patent_office(patent_number)

        patent_data = {
            'patent_number': patent_number,
            'patent_office': patent_office,
            'download_timestamp': datetime.now().isoformat(),
            'target_language': target_language,
            'bibliographic_data': {},
            'description': {},
            'claims': {},
            'abstract': None,
            'title': None,
            'status': {
                'biblio_retrieved': False,
                'description_retrieved': False,
                'claims_retrieved': False,
                'sources_used': []
            }
        }

        # Step 1: Get bibliographic data from EPO
        if self.epo_client:
            logger.debug("Fetching bibliographic data from EPO")
            try:
                biblio = self.epo_client.get_biblio(patent_number)
                if biblio and biblio.get('titles'):
                    patent_data['bibliographic_data'] = biblio
                    patent_data['status']['biblio_retrieved'] = True
                    patent_data['status']['sources_used'].append('EPO-OPS')

                    for title_info in biblio.get('titles', []):
                        if title_info.get('language') == target_language:
                            patent_data['title'] = title_info.get('title')
                            break
                    if not patent_data['title'] and biblio.get('titles'):
                        patent_data['title'] = biblio['titles'][0].get('title')

                    if biblio.get('abstract'):
                        patent_data['abstract'] = biblio['abstract']
            except Exception as e:
                logger.warning("EPO biblio error", error=str(e))

        # Step 2: Get full text based on patent office
        if patent_office == 'US':
            # For US patents, use USPTO APIs
            logger.debug("Fetching from USPTO")
            try:
                uspto_data = self.uspto_client.get_patent_claims(patent_number)
                if uspto_data.get('claims'):
                    patent_data['claims'] = {
                        'claims': uspto_data['claims'],
                        'original_language': 'en',
                        'source': 'USPTO-PatentsView'
                    }
                    patent_data['status']['claims_retrieved'] = True
                    patent_data['status']['sources_used'].append('USPTO-PatentsView')

                if uspto_data.get('abstract') and not patent_data['abstract']:
                    patent_data['abstract'] = uspto_data['abstract']
                if uspto_data.get('title') and not patent_data['title']:
                    patent_data['title'] = uspto_data['title']
            except Exception as e:
                logger.warning("USPTO PatentsView error", error=str(e))

            # Try USPTO PatFT for description
            try:
                patft_data = self.uspto_client.get_full_text_from_patft(patent_number)

                if patft_data.get('description_paragraphs'):
                    patent_data['description'] = {
                        'paragraphs': patft_data['description_paragraphs'],
                        'original_language': 'en',
                        'source': 'USPTO-PatFT'
                    }
                    patent_data['status']['description_retrieved'] = True
                    patent_data['status']['sources_used'].append('USPTO-PatFT')

                if patft_data.get('claims') and not patent_data['status']['claims_retrieved']:
                    patent_data['claims'] = {
                        'claims': patft_data['claims'],
                        'original_language': 'en',
                        'source': 'USPTO-PatFT'
                    }
                    patent_data['status']['claims_retrieved'] = True
            except Exception as e:
                logger.warning("USPTO PatFT error", error=str(e))

        elif patent_office == 'EP' and self.epo_client:
            # For EP patents, use EPO OPS
            logger.debug("Fetching from EPO OPS")
            try:
                description = self.epo_client.get_description(patent_number)
                if description and description.get('paragraphs'):
                    patent_data['description'] = description
                    patent_data['status']['description_retrieved'] = True
                    patent_data['status']['sources_used'].append('EPO-OPS')
            except Exception as e:
                logger.warning("EPO description error", error=str(e))

            try:
                claims = self.epo_client.get_claims(patent_number)
                if claims and claims.get('claims'):
                    patent_data['claims'] = claims
                    patent_data['status']['claims_retrieved'] = True
            except Exception as e:
                logger.warning("EPO claims error", error=str(e))

        # Step 3: Fallback to Google Patents
        if not patent_data['status']['description_retrieved'] or not patent_data['status']['claims_retrieved']:
            logger.debug("Fetching from Google Patents")
            try:
                google_data = self.google_client.get_patent_data(patent_number, target_language)

                if google_data.get('description_paragraphs') and not patent_data['status']['description_retrieved']:
                    patent_data['description'] = {
                        'paragraphs': google_data['description_paragraphs'],
                        'original_language': google_data.get('original_language', 'en'),
                        'source': 'Google-Patents'
                    }
                    patent_data['status']['description_retrieved'] = True
                    patent_data['status']['sources_used'].append('Google-Patents')

                if google_data.get('claims') and not patent_data['status']['claims_retrieved']:
                    patent_data['claims'] = {
                        'claims': google_data['claims'],
                        'original_language': google_data.get('original_language', 'en'),
                        'source': 'Google-Patents'
                    }
                    patent_data['status']['claims_retrieved'] = True

                if google_data.get('abstract') and not patent_data['abstract']:
                    patent_data['abstract'] = google_data['abstract']

                if google_data.get('title') and not patent_data['title']:
                    patent_data['title'] = google_data['title']

            except Exception as e:
                logger.warning("Google Patents error", error=str(e))

        # Build full_text for compatibility
        full_text_parts = []
        if patent_data.get('title'):
            full_text_parts.append(f"Title: {patent_data['title']}")
        if patent_data.get('abstract'):
            full_text_parts.append(f"\nAbstract:\n{patent_data['abstract']}")
        if patent_data.get('description', {}).get('paragraphs'):
            desc_text = '\n'.join(p['text'] for p in patent_data['description']['paragraphs'])
            full_text_parts.append(f"\nDescription:\n{desc_text}")
        if patent_data.get('claims', {}).get('claims'):
            claims_text = '\n'.join(f"{c['number']}. {c['text']}" for c in patent_data['claims']['claims'])
            full_text_parts.append(f"\nClaims:\n{claims_text}")

        patent_data['full_text'] = '\n'.join(full_text_parts)

        logger.info(
            "Patent download complete",
            patent_number=patent_number,
            title_length=len(patent_data.get('title', '') or ''),
            abstract_length=len(patent_data.get('abstract', '') or ''),
            claims_count=len(patent_data.get('claims', {}).get('claims', [])),
            description_paragraphs=len(patent_data.get('description', {}).get('paragraphs', [])),
            sources=patent_data['status']['sources_used']
        )

        return patent_data


# Singleton instance
_patent_downloader: Optional[PatentDownloader] = None


def get_patent_downloader() -> PatentDownloader:
    """Get or create the patent downloader instance."""
    global _patent_downloader
    if _patent_downloader is None:
        _patent_downloader = PatentDownloader()
    return _patent_downloader
