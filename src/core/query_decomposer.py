"""
Deterministic Query Decomposer - Lightweight zero-LLM splitter for compound queries
Detects multi-clause user prompts and classifies sub-queries into tabular or semantic
"""
import re
from typing import List, Dict, Any, Optional
from loguru import logger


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
        Returns: (cleaned_question, document_ids)

        Examples:
        - "@report.pdf How many bugs?" -> ("How many bugs?", [doc_id])
        - "@my tasks Count by Status" -> ("Count by Status", [doc_id])
        """
        # Find all @mentions (quoted or unquoted)
        # Pattern: @"filename.ext" or @filename
        mention_pattern = r'@"([^"]+)"|@(\S+)'
        mentions = re.findall(mention_pattern, question)

        if not mentions:
            return question, []

        # Get all indexed documents
        all_docs = self.db.get_all_documents()
        matched_doc_ids = []

        for quoted_name, unquoted_name in mentions:
            mention_text = quoted_name or unquoted_name
            mention_lower = mention_text.lower()

            # Find matching document (exact match or case-insensitive substring)
            for doc in all_docs:
                doc_lower = doc.filename.lower()
                if doc_lower == mention_lower or mention_lower in doc_lower:
                    if doc.id not in matched_doc_ids:
                        matched_doc_ids.append(doc.id)
                    break

        # Remove all @mentions from question
        cleaned_question = re.sub(mention_pattern, '', question).strip()

        return cleaned_question, matched_doc_ids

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
        Classify as 'tabular_exact' or 'rag_semantic'
        """
        lower_q = question.lower().strip()

        # Tabular patterns (high confidence indicators)
        tabular_patterns = [
            # Aggregation queries (COUNT, GROUP BY, SUM, AVG)
            r'\b(how many|count|how much|total|sum|average|avg|group by|breakdown)\b',  # Aggregations
            r'\bby\s+\w+',  # "by <column>" pattern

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
        ]

        for pattern in tabular_patterns:
            if re.search(pattern, lower_q, re.IGNORECASE):
                return 'tabular_exact'

        return 'rag_semantic'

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
