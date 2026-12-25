"""
Deterministic Query Decomposer - Lightweight zero-LLM splitter for compound queries
Detects multi-clause user prompts and classifies sub-queries into tabular or semantic
"""
import re
from typing import List, Dict, Any, Optional
from loguru import logger
from difflib import SequenceMatcher


class QueryDecomposer:
    """
    Decompose compound user queries into independent sub-queries
    without LLM overhead. Detects connectors and classifies intent.
    """

    def __init__(self, db_manager, spreadsheet_schemas: Optional[List[Dict[str, Any]]] = None):
        self.db = db_manager
        self.spreadsheet_schemas = spreadsheet_schemas or []
        self._build_column_index()

    def _build_column_index(self):
        """Index all spreadsheet columns for fast lookup"""
        self.known_columns = set()
        for doc_id in self.db.get_all_documents():
            try:
                schemas = self.db.get_spreadsheet_schemas(doc_id.id)
                for schema in schemas:
                    for col in schema['columns']:
                        self.known_columns.add(col.lower())
            except Exception:
                pass

    def decompose(self, question: str) -> List[Dict[str, Any]]:
        """
        Decompose a question into sub-queries
        Returns: [{'text': str, 'type': 'tabular_exact'|'rag_semantic', 'intent': str}]
        """
        # Try to split on explicit connectors
        sub_questions = self._split_by_connectors(question)

        if len(sub_questions) == 1:
            # Single question - classify it
            question_type = self._classify_question(question)
            return [{
                'text': question,
                'type': question_type,
                'intent': self._extract_intent(question)
            }]

        # Multiple questions - classify each
        results = []
        for sub_q in sub_questions:
            question_type = self._classify_question(sub_q)
            results.append({
                'text': sub_q,
                'type': question_type,
                'intent': self._extract_intent(sub_q)
            })

        logger.info(f"Decomposed '{question[:50]}...' into {len(results)} sub-queries")
        return results

    def parse_at_mentions(self, question: str) -> tuple[str, List[int]]:
        """
        Parse @filename mentions in question and resolve to document_ids
        Supports: @filename, @"filename with spaces", @partial_name
        Returns: (cleaned_question, document_ids)

        Examples:
        - "@report.pdf How many bugs?" -> ("How many bugs?", [doc_id])
        - "@my tasks Count by Status" -> ("Count by Status", [doc_id])
        - "@my_tasks" and "@my tasks" both resolve to "my tasks_<pid>.xlsx"
        """
        import os

        all_docs = self.db.get_all_documents()
        if not all_docs:
            return question, []

        def normalize_name(text: str) -> str:
            """Normalize spaces, underscores, hyphens to single underscore"""
            return re.sub(r'[\s_\-]+', '_', text.lower())

        def matches_normalized(candidate: str, target_norm: str) -> bool:
            """Check if candidate matches target after normalization"""
            return normalize_name(candidate) == target_norm

        # Build document normalization info
        doc_info = []
        for doc in all_docs:
            filename = doc.filename.lower()
            stem, ext = os.path.splitext(filename)

            # Three match priorities for each document
            full_norm = normalize_name(filename)
            stem_norm = normalize_name(stem)
            # Base (stem without temp suffix _\d+)
            base_stem = re.sub(r'_\d+$', '', stem)
            base_norm = normalize_name(base_stem) if base_stem != stem else None

            doc_info.append({
                'doc': doc,
                'full': (full_norm, filename),
                'stem': (stem_norm, stem),
                'base': (base_norm, base_stem) if base_norm else None,
                'full_len': len(full_norm),
            })

        mention_spans = []
        deduplicated_docs = {}

        # Scan for quoted mentions: @"..."
        for match in re.finditer(r'@"([^"]*)"', question):
            mention_text = match.group(1).lower()
            start, end = match.span()

            best_doc = None
            best_priority = 999

            # Try to match - highest priority wins
            for entry in sorted(doc_info, key=lambda x: -x['full_len']):
                if matches_normalized(mention_text, entry['full'][0]) and 0 < best_priority:
                    best_doc = entry['doc']
                    best_priority = 0
                elif matches_normalized(mention_text, entry['stem'][0]) and 1 < best_priority:
                    best_doc = entry['doc']
                    best_priority = 1
                elif entry['base'] and matches_normalized(mention_text, entry['base'][0]) and 2 < best_priority:
                    best_doc = entry['doc']
                    best_priority = 2

            if best_doc:
                deduplicated_docs[best_doc.id] = best_doc
                mention_spans.append((start, end))

        # Scan for unquoted mentions: @word(s) with longest-first matching
        pos = 0
        while pos < len(question):
            at_pos = question.find('@', pos)
            if at_pos == -1:
                break

            if at_pos > 0 and question[at_pos - 1] == '"':
                # Already handled quoted mention
                pos = at_pos + 1
                continue

            best_doc = None
            best_end = None
            best_priority = 999

            # Try to match from this @position - try longest first
            remaining = question[at_pos + 1:]

            for end_offset in range(len(remaining), 0, -1):
                candidate = remaining[:end_offset]

                # Check boundary: must end cleanly
                if at_pos + 1 + end_offset < len(question):
                    next_char = question[at_pos + 1 + end_offset]
                    if not (next_char in ' @\t\n.,?!:;)' or next_char.isspace()):
                        continue

                # Try to match against each document
                for entry in sorted(doc_info, key=lambda x: -x['full_len']):
                    if matches_normalized(candidate, entry['full'][0]) and 0 < best_priority:
                        best_doc = entry['doc']
                        best_end = at_pos + 1 + end_offset
                        best_priority = 0
                    elif matches_normalized(candidate, entry['stem'][0]) and 1 < best_priority:
                        best_doc = entry['doc']
                        best_end = at_pos + 1 + end_offset
                        best_priority = 1
                    elif entry['base'] and matches_normalized(candidate, entry['base'][0]) and 2 < best_priority:
                        best_doc = entry['doc']
                        best_end = at_pos + 1 + end_offset
                        best_priority = 2

                # Stop after first match (longest)
                if best_doc:
                    break

            if best_doc:
                deduplicated_docs[best_doc.id] = best_doc
                mention_spans.append((at_pos, best_end))
                pos = best_end
            else:
                pos = at_pos + 1

        # Remove matched spans in reverse order
        cleaned = question
        for start, end in sorted(mention_spans, reverse=True):
            cleaned = cleaned[:start] + ' ' + cleaned[end:]

        # Clean up any remaining unmatched @mentions
        cleaned = re.sub(r'@"[^"]*"', ' ', cleaned)
        cleaned = re.sub(r'@\S+', ' ', cleaned)

        # Collapse extra whitespace
        cleaned = re.sub(r'\s+', ' ', cleaned).strip()

        matched_doc_ids = list(deduplicated_docs.keys())
        return cleaned, matched_doc_ids

    def _has_dependent_pronoun(self, text: str) -> bool:
        """
        Check if text starts with a dependent pronoun (its, their, his, her, it, they, that, this)
        that likely refers back to a previous clause
        """
        lower_text = text.lower().strip()
        dependent_pronouns = [
            'its ',
            'their ',
            'his ',
            'her ',
            'it ',
            'they ',
            'that ',
            'this ',
        ]
        return any(lower_text.startswith(pronoun) for pronoun in dependent_pronouns)

    def _split_by_connectors(self, question: str) -> List[str]:
        """
        Split question on explicit multi-clause connectors ONLY
        Does NOT break single tabular filters like "Status QA Completed and Priority Major"
        ALSO does NOT break if second fragment starts with dependent pronoun (its, their, etc.)
        """
        # Patterns that signal INDEPENDENT clauses (new questions)
        # Excludes bare " and " which is used in multi-condition filters
        independent_connectors = [
            r'\s+and\s+what\s+(?:is|are)',  # "and what is"
            r'\s+and\s+also\s+',              # "and also"
            r'\s+and\s+please\s+',            # "and please"
            r'\s+and\s+explain\s+',           # "and explain"
            r'\s+and\s+describe\s+',          # "and describe"
            r';\s*',                           # semicolon separator
            r'\?\s+(?:and\s+|what\s+|where\s+)',  # question mark followed by new clause
        ]

        question_lower = question.lower()

        # Try to split on independent connectors
        for pattern in independent_connectors:
            if re.search(pattern, question_lower):
                # Found a potential split point
                parts = re.split(pattern, question, flags=re.IGNORECASE)
                split_parts = [p.strip() for p in parts if p.strip()]

                # Check if any subsequent part starts with dependent pronoun
                # If it does, the split is likely incorrect (pronoun refers back to Part 1)
                if len(split_parts) > 1:
                    # Check if any part after the first starts with dependent pronoun
                    for i in range(1, len(split_parts)):
                        if self._has_dependent_pronoun(split_parts[i]):
                            # Dependent pronoun detected - don't split
                            logger.debug(f"Dependent pronoun guard: not splitting at pattern '{pattern}' because fragment starts with dependent pronoun")
                            return [question]  # Return unsplit

                # No dependent pronouns - safe to split
                return split_parts

        # Check for multiple distinct questions (multiple "?")
        if question.count('?') >= 2:
            # Split on ? but rejoin properly
            parts = re.split(r'\?+', question)
            questions = []
            for i, part in enumerate(parts):
                part = part.strip()
                if part:
                    questions.append(part if i == len(parts) - 1 else part + '?')

            # Check if any subsequent question starts with dependent pronoun
            if len(questions) > 1:
                for i in range(1, len(questions)):
                    if self._has_dependent_pronoun(questions[i]):
                        # Dependent pronoun detected - don't split
                        logger.debug(f"Dependent pronoun guard: not splitting on multiple '?' because fragment starts with dependent pronoun")
                        return [question]  # Return unsplit

            if len(questions) > 1:
                return questions

        # Single question - no split
        return [question]

    def _classify_question(self, question: str) -> str:
        """
        Classify as 'tabular_exact', 'document_overview', or 'rag_semantic'
        """
        lower_q = question.lower().strip()

        # Document overview patterns (what documents/files do you have)
        # First try strict patterns
        overview_patterns = [
            r'\b(what\s+(?:info|information|data|documents|files|do\s+you\s+have)|what\s+.*\s+do\s+you\s+have)',
            r'\b(what\s+can\s+you\s+tell\s+me|what\s+have\s+you\s+got)',
            r'\bwhat\s+.*\s+available',
        ]

        for pattern in overview_patterns:
            if re.search(pattern, lower_q, re.IGNORECASE):
                return 'document_overview'

        # If no strict pattern match, try fuzzy matching for typos/merged words
        if self._fuzzy_match_intent(lower_q, ['info', 'information', 'data', 'available']):
            return 'document_overview'

        # Tabular patterns (high confidence indicators)
        tabular_patterns = [
            # Aggregation queries (COUNT, GROUP BY, SUM, AVG)
            r'\b(how many|count|how much|total|sum|average|avg|group by|breakdown)\b',  # Aggregations
            r'\bby\s+\w+',  # "by <column>" pattern

            # Value-only COUNT queries: "how many X are <value>" without explicit column name
            r'\b(how many|count)\s+\w+\s+(?:is|are)\s+',  # e.g., "how many bugs are Ready to PROD?"

            # IDs-only queries: "give me IDs for X", "list ticket IDs", "show keys" (including plurals)
            r'\b(?:give|show|list|get|fetch)\s+(?:me\s+)?(?:just\s+)?(?:the\s+)?(?:ticket\s+|issue\s+)?(ids?|keys?)',

            # Explicit filtering patterns
            r'\b(all|show|list|get|find)\b.*\b(where|with|having)\b',  # "show X where"
            r'\bwhere\s+(?:\w+\s+)*\w+\s+(?:is|=|equals)',              # "where X is/="
            r'\bwith\s+(?:\w+\s+)*\w+\s+',                              # "with X" (flexible column names with spaces)

            # Null/empty patterns
            r'\b(null|empty|blank|missing)\b',                          # Null checks

            # Common spreadsheet columns with operators
            r'\b(status|priority|assignee|resolution|degree|surname|name|id|issue\s+type|issue\s+key)\s+(?:is|=|equals|with)',

            # Multi-condition filters
            r'\s+and\s+(?:with|where|is|=)',  # "and with/where X" in same query

            # ID patterns (like IM-1320, AI-12196)
            r'\b[A-Z]+[\-][0-9]+\b',  # Exact ID lookups

            # Person/assignment queries: expanded activity verbs
            r'\b(?:working\s+on|working\s+at|assigned\s+to|assigned|on\s+what.*working|what\s+.*\s+doing|what\s+.*\s+handling|what\s+.*\s+work)\b',
            r"'s\s+(?:tasks|work|bugs|tickets|issues)",  # "<name>'s tasks"
            r'\b(?:who\s+is|tell\s+me\s+about|show)\s+',  # "who is <name>", "tell me about <name>"
        ]

        for pattern in tabular_patterns:
            if re.search(pattern, lower_q, re.IGNORECASE):
                return 'tabular_exact'

        return 'rag_semantic'

    @staticmethod
    @staticmethod
    def _fuzzy_match_intent(text: str, keywords: list) -> bool:
        """
        Fuzzy match keywords using difflib.SequenceMatcher for typos, merged words, transpositions.
        Handles: "what ifno youhave" → "what info you have" via similarity matching.
        Only triggers on short queries (<= 8 words) to avoid false positives.
        Threshold: >= 0.78 similarity.
        """
        lower_text = text.lower().strip()

        # Quick check: exact keyword presence
        if any(kw in lower_text for kw in keywords):
            return True

        # Guard: only apply fuzzy matching to short queries (avoid false positives)
        word_count = len(lower_text.split())
        if word_count > 8:
            return False

        # Canonical overview phrases to match against
        canonical_phrases = [
            'what info do you have',
            'what information do you have',
            'what info you have',
            'what data do you have',
            'what documents do you have',
            'what files do you have',
            'whats in my docs',
        ]

        # Compare query against canonical phrases using two strategies:
        # 1. Raw lowercase comparison (preserves word boundaries)
        # 2. Whitespace-stripped comparison (catches merged words like "whatifnoyouhave")
        for canonical in canonical_phrases:
            # Strategy 1: Raw text similarity (higher threshold to avoid false positives)
            ratio = SequenceMatcher(None, lower_text, canonical).ratio()
            if ratio >= 0.85:
                logger.debug(f"Fuzzy match (raw): '{lower_text}' vs '{canonical}' (ratio: {ratio:.2f})")
                return True

            # Strategy 2: Whitespace-stripped similarity (catches "whatifnoyouhave")
            # Only use stripped matching if text is very similar when spaces removed
            stripped_text = re.sub(r'\s+', '', lower_text)
            stripped_canonical = re.sub(r'\s+', '', canonical)
            ratio_stripped = SequenceMatcher(None, stripped_text, stripped_canonical).ratio()
            if ratio_stripped >= 0.80:
                logger.debug(f"Fuzzy match (stripped): '{stripped_text}' vs '{stripped_canonical}' (ratio: {ratio_stripped:.2f})")
                return True

        return False

    def _extract_intent(self, question: str) -> str:
        """Extract intent type from question"""
        lower_q = question.lower().strip()

        if re.search(r'\b(null|empty|blank|missing)\b', lower_q):
            return 'null_check'
        elif re.search(r'(?:where|with)\s+(?:\w+)\s+(?:=|is|equals|equal\s+to|with)?', lower_q):
            return 'exact_filter'
        elif re.search(r'\b(all|show|list|count)\b', lower_q):
            return 'list_filter'
        else:
            return 'semantic_question'

    def should_route_to_tabular(self, question: str, available_schemas: List[Dict]) -> bool:
        """
        Decide if this question should route to TabularQueryEngine
        (Must have tabular signal AND have matching spreadsheets)
        """
        if not available_schemas:
            return False

        # Build set of known columns
        known_columns = set()
        for schema in available_schemas:
            for col in schema['columns']:
                known_columns.add(col.lower())

        # Check for tabular patterns
        lower_q = question.lower()

        # Must match a column name or have null/empty check
        has_column_ref = any(col in lower_q for col in known_columns)
        has_null_check = re.search(r'\b(null|empty|blank|missing)\b', lower_q)

        return has_column_ref or has_null_check
