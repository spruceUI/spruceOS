"""Shared game-title normalization and matching for boxart and ScreenScraper."""

import re
from collections.abc import Set
from typing import Optional


class GameNameMatcher:
    ABBREVIATIONS = {
        "dq": "dragon quest", "ff": "final fantasy", "zelda": "legend of zelda",
        "tloz": "legend of zelda", "mario": "super mario", "smb": "super mario bros",
        "smw": "super mario world", "sf": "street fighter", "mk": "mortal kombat",
        "dk": "donkey kong", "dkc": "donkey kong country", "cv": "castlevania",
        "mm": "mega man", "dr": "doctor", "st": "saint", "mr": "mister",
    }
    NUM_TO_ROMAN = {
        "1": "i", "2": "ii", "3": "iii", "4": "iv", "5": "v",
        "6": "vi", "7": "vii", "8": "viii", "9": "ix", "10": "x",
    }
    STOPWORDS = {"and", "the", "of", "in", "is", "a", "an"}

    def __init__(self, preferred_region=None):
        self.preferred_region = preferred_region

    @staticmethod
    def normalize_name(value: str) -> str:
        """Remove (...) and [...] tags and normalize spaces and separators."""

        # Remove parentheses and brackets
        value = re.sub(r"\([^)]*\)", "", value)
        value = re.sub(r"\[[^\]]*\]", "", value)
        # Normalize spaces, dashes, underscores, commas
        value = re.sub(r"[\s\-_,]+", " ", value)
        return value.strip()

    def preprocess_token(self, token: str) -> str:
        token = token.lower()
        if token in self.ABBREVIATIONS:
            return self.ABBREVIATIONS[token]
        return self.NUM_TO_ROMAN.get(token, token)

    @staticmethod
    def edit_distance(a: str, b: str) -> int:
        """
        Calculate Levenshtein edit distance between two strings.
        Imported from Rust implementation for better fuzzy matching.
        """
        a_len = len(a)
        b_len = len(b)
        
        # Initialize previous row
        previous = list(range(b_len + 1))
        current = [0] * (b_len + 1)

        for i in range(1, a_len + 1):
            current[0] = i
            for j in range(1, b_len + 1):
                cost = 0 if a[i - 1] == b[j - 1] else 1
                current[j] = min(
                        previous[j] + 1,        # deletion
                        current[j - 1] + 1,     # insertion
                        previous[j - 1] + cost  # substitution
                )
            previous, current = current, previous
        return previous[b_len]

    @classmethod
    def tokens_match(cls, a: str, b: str) -> bool:
        """
        Check if two tokens match using exact, substring, or fuzzy matching.
        Optimized to use Levenshtein sparingly for performance on low-power devices.
        """
        # Exact match (fastest)
        if a == b:
            return True

        a_len = len(a)
        b_len = len(b)

        # Substring match (very fast, only if shorter token is >= 3 chars)
        if a in b or b in a:
            if min(a_len, b_len) >= 3:
                return True

        # Levenshtein fuzzy match - ONLY for short-medium tokens (4-8 chars)
        # where typos are most common, and only if lengths are similar
        min_len, max_len = min(a_len, b_len), max(a_len, b_len)
        return 4 <= min_len <= 8 and max_len - min_len <= 2 \
                and cls.edit_distance(a, b) <= 1 # Only allow 1 character difference for speed

    @staticmethod
    def split_long_token(token: str) -> Set[str]:
        """
        For long concatenated words with no spaces, generate simple split.
        Example: "dragonball" -> {"dragonball", "dragon", "ball"}
        """
        token = token.lower()
        if len(token) < 6 or " " in token:
            return {token}

        # Simple heuristic: split near the middle
        middle = len(token) // 2
        return {token, token[:middle], token[middle:]}

    def tokenize(self, value: str) -> Set[str]:
        """Convert string to set of tokens, preprocess abbreviations/numbers, remove stopwords"""

        value = re.sub(r"[_-]", " ", value).lower()
        value = re.sub(r"[^\w\s]+", " ", value)  # remove punctuation
        tokens = set()
        for token in value.split():
            if token in self.STOPWORDS:
                continue
            tokens.update(self.split_long_token(self.preprocess_token(token)))
        return tokens

    def weighted_similarity(self, target_tokens: Set[str], candidate_tokens: Set[str]) -> float:
        """
        Calculate weighted similarity between ROM tokens (target) and candidate tokens.
        Improved algorithm from Rust implementation with better matching and penalties.
        """

        if not target_tokens or not candidate_tokens:
            return 0.0
        matched = set()
        # Use improved token matching logic
        for target in target_tokens:
            for candidate in candidate_tokens:
                if self.tokens_match(target, candidate):
                    matched.add(target)
                    break

        # Base score: fraction of ROM tokens that matched
        coverage = len(matched) / len(target_tokens)

        # Penalty for missing ROM tokens (important - these are what the user expects)
        missing_penalty = sum(0.0 if token == "i" else 0.25
                              for token in target_tokens - matched)

        # Small penalty for extra candidate tokens (less important)
        extra_penalty = max(len(candidate_tokens) - len(target_tokens), 0) * 0.05
        return max(coverage - missing_penalty - extra_penalty, 0.0)

    def f1_similarity(self, target_tokens: Set[str], candidate_tokens: Set[str]) -> float:
        """Harmonic mean of title-word coverage and precision (penalizes extra words too)."""
        if not target_tokens or not candidate_tokens:
            return 0.0
        matched_target = {
            token for token in target_tokens
            if any(self.tokens_match(token, candidate) for candidate in candidate_tokens)
        }
        matched_candidate = {
            token for token in candidate_tokens
            if any(self.tokens_match(token, target) for target in target_tokens)
        }
        coverage = len(matched_target) / len(target_tokens)
        precision = len(matched_candidate) / len(candidate_tokens)
        return 2 * coverage * precision / (coverage + precision) if coverage + precision else 0.0

    def find_best_match(self, target: str, candidates: list[str],
                        cached_tokens=None) -> Optional[str]:
        """
        Same exact/fuzzy scoring and tie-breakers historically used by boxart.
        Find the best match from the cached list.
        Improved algorithm from Rust implementation with exact match fast path.
        """
        if not candidates:
            return None
        normalized_target = self.normalize_name(target)
        target_lower = normalized_target.lower()

        # Fast path: exact match after normalization
        for candidate in candidates:
            candidate_name = candidate.replace(".png", "")
            if target_lower == self.normalize_name(candidate_name).lower():
                return candidate

        # Fuzzy matching - check same starting letter first for speed
        target_tokens = self.tokenize(normalized_target)

        # Get first letter of ROM (after normalization)
        first_letter = target_lower[0] if target_lower else ""

        # Separate candidates by starting letter
        same_letter = [
            candidate for candidate in candidates
            if candidate and candidate.lower()[0] == first_letter
        ]

        # Check same-letter candidates first
        best_score = 0.0
        best_candidates = []
        for candidate in same_letter:
            candidate_name = candidate.replace(".png", "")
            tokens = (cached_tokens or {}).get(candidate)
            if tokens is None:
                tokens = self.tokenize(self.normalize_name(candidate_name))
            score = self.weighted_similarity(target_tokens, tokens)

            # Use small epsilon for floating point comparison
            if score > best_score + 0.001:
                best_score, best_candidates = score, [candidate]
            elif abs(score - best_score) <= 0.001:
                best_candidates.append(candidate)

            # Early exit: if we found an excellent match (85%+), stop searching
            if best_score >= 0.85:
                break

        # If no good match in same-letter section, bail out (don't check other letters)
        # Raised threshold from 0.3 to 0.4 (matches Rust implementation)
        if not best_candidates or best_score < 0.4:
            return None

        # Preferred region tie-breaker
        if self.preferred_region:
            for candidate in best_candidates:
                for region in re.findall(r"\(([^)]*?)\)", candidate, re.IGNORECASE):
                    if self.preferred_region in region.upper():
                        return candidate

        # Shortest filename tie-breaker
        return min(best_candidates, key=len)
