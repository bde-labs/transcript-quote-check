import io
import unittest
from unittest.mock import patch
from typing import List, Optional
from transcript_quote_check.load import InputError, read_text
from transcript_quote_check.vtt import Cue, Transcript, parse_transcript, timestamp
from transcript_quote_check.quotes import Quote, QuoteResult, check_quotes, find_quotes
from transcript_quote_check.report import render
from transcript_quote_check.cli import main


def parse(block: str) -> Transcript:
    return parse_transcript("WEBVTT\n\n" + block)


def cue(start: str = "00:00.000", end: str = "00:02.000", payload: str = "hello", ident: str = "a") -> str:
    return ident + "\n" + start + " --> " + end + "\n" + payload


def verdict(text: str, cues: List[Cue], anchor_cue: Optional[str] = None, anchor_time: Optional[str] = None) -> str:
    return check_quotes([Quote(1, text, anchor_cue, anchor_time)], cues)[0].verdict


class ReadTests(unittest.TestCase):
    def test_read_bom_removed(self) -> None:
        self.assertEqual(read_text('x', lambda p, n: b'\xef\xbb\xbfhello'), 'hello')
    def test_read_not_utf8_raises(self) -> None:
        with self.assertRaisesRegex(InputError, 'file is not valid UTF-8'):
            read_text('x', lambda p, n: b'\xff')
    def test_read_exactly_2097152_bytes_ok(self) -> None:
        self.assertEqual(len(read_text('x', lambda p, n: b'a' * 2097152)), 2097152)
    def test_read_2097153_bytes_raises(self) -> None:
        with self.assertRaisesRegex(InputError, 'file is too large'):
            read_text('x', lambda p, n: b'a' * n)
    def test_read_oserror_raises(self) -> None:
        def fail(p: str, n: int) -> bytes:
            raise OSError()
        with self.assertRaisesRegex(InputError, 'cannot read file'):
            read_text('x', fail)


class TranscriptTests(unittest.TestCase):
    def test_missing_header_separator_reports_and_keeps_cue(self) -> None:
        for block in ('00:00.000 --> 00:01.000\nhello\n', 'long-id\n00:00.000 --> 00:01.000\nhello\n'):
            with self.subTest(block=block):
                result = parse_transcript('WEBVTT\n' + block)
                self.assertIn((2, 'missing blank line after WEBVTT header'), result.findings)
                self.assertEqual([c.text for c in result.cues], ['hello'])

    def test_whitespace_payload_is_preserved_and_timing_arrow_fails_closed(self) -> None:
        for whitespace in (' ', '\t', '  \t'):
            with self.subTest(whitespace=whitespace):
                ordinary = parse('00:00.000 --> 00:01.000\nAlpha\n' + whitespace + '\nBeta')
                self.assertEqual(ordinary.findings, [])
                self.assertEqual(ordinary.cues[0].text, 'Alpha Beta')
                malformed = parse('00:00.000 --> 00:01.000\nAlpha\n' + whitespace + '\n00:01.000 --> 00:02.000\nBeta\n\n00:02.000 --> 00:03.000\nGamma')
                self.assertEqual(malformed.findings, [(6, 'cue payload contains timing arrow or missing cue separator')])
                self.assertEqual(malformed.cues, [])
                self.assertEqual(verdict('Alpha Gamma', malformed.cues), 'not-found')
        malformed_arrow = parse('00:00.000 --> 00:01.000\nAlpha\nx-->y\nBeta\n\n00:02.000 --> 00:03.000\nGamma')
        self.assertEqual(malformed_arrow.cues, [])
        self.assertTrue(malformed_arrow.findings)
        self.assertIn((2, 'missing blank line after WEBVTT header'),
                      parse_transcript('WEBVTT\n  \n00:00.000 --> 00:01.000\nAlpha').findings)

    def test_header_ok(self) -> None:
        self.assertEqual(parse_transcript('WEBVTT\n').findings, [])
    def test_header_with_trailing_text_ok(self) -> None:
        self.assertEqual(parse_transcript('WEBVTT text\n').findings, [])
    def test_header_arrow_is_invalid(self) -> None:
        self.assertEqual(parse_transcript('WEBVTT bad --> header\n').findings, [(1, 'first line is not WEBVTT')])

    def test_cue_character_references_decoded_after_removing_tags(self) -> None:
        result = parse('00:00.000 --> 00:01.000\n<b>Fish &amp; chips</b> &lt;code&gt; &#x41; &amp;lt;')
        self.assertEqual(result.cues[0].text, 'Fish & chips <code> A &lt;')
        self.assertEqual(verdict('Fish & chips <code> A &lt;', result.cues), 'found')
        self.assertEqual(verdict('Fish & chips', result.cues, anchor_time='00:00.000'), 'found-at-anchor')

    def test_character_references_follow_html_data_state(self) -> None:
        result = parse('00:00.000 --> 00:01.000\n&noteworthy')
        self.assertEqual(result.cues[0].text, '¬eworthy')

    def test_entities_split_by_tags_are_not_joined_before_decoding(self) -> None:
        result = parse('00:00.000 --> 00:01.000\n&am<b></b>p;')
        self.assertEqual(result.cues[0].text, '&amp;')

    def test_nonbreaking_spaces_match_ordinary_spaces(self) -> None:
        result = parse('00:00.000 --> 00:01.000\nhello&nbsp;world')
        self.assertEqual(result.cues[0].text, 'hello world')
        self.assertEqual(check_quotes(find_quotes('"hello\u00a0world"'), result.cues)[0].verdict, 'found')

    def test_decoded_line_breaks_normalized(self) -> None:
        result = parse('00:00.000 --> 00:01.000\nhello&' + '#' + '10;world')
        self.assertEqual(result.cues[0].text, 'hello world')
        self.assertEqual(check_quotes(find_quotes('"hello world"'), result.cues)[0].verdict, 'found')

    def test_oversized_numeric_character_references_do_not_crash(self) -> None:
        for digits, expected in [('9' * 5000, '\ufffd'), ('0' * 5000 + '65', 'A')]:
            cue_text = '&' + '#' + digits + ';'
            result = parse('00:00.000 --> 00:01.000\n' + cue_text)
            self.assertEqual(result.cues[0].text, expected)

    def test_header_wrong_first_line(self) -> None:
        self.assertEqual(parse_transcript('bad').findings, [(1, 'first line is not WEBVTT')])
    def test_header_webvtt_prefix_without_space_is_wrong(self) -> None:
        self.assertEqual(parse_transcript('WEBVTTbad').findings, [(1, 'first line is not WEBVTT')])
    def test_empty_file_has_header_finding(self) -> None:
        self.assertEqual(parse_transcript(''), Transcript([], [(1, 'first line is not WEBVTT')]))
    def test_crlf_and_cr_line_endings(self) -> None:
        self.assertEqual(len(parse_transcript('WEBVTT\r\n\r' + cue()).cues), 1)
    def test_note_block_skipped(self) -> None:
        self.assertEqual(parse('NOTE hello\nstuff').findings, [])
    def test_style_and_region_blocks_skipped(self) -> None:
        self.assertEqual(parse('STYLE\nx\n\nREGION\ny').findings, [])
        self.assertEqual(parse('STYLE \t\nx\n\nREGION\t \ny').cues, [])
    def test_style_and_region_prefixes_can_be_cue_identifiers(self) -> None:
        for ident in ('STYLE speaker', 'REGION speaker'):
            with self.subTest(ident=ident):
                result = parse(cue(ident=ident))
                self.assertEqual(result.findings, [])
                self.assertEqual(result.cues[0].ident, ident)
                self.assertEqual(verdict('hello', result.cues, anchor_cue=ident), 'found-at-anchor')

    def test_reserved_identifiers_before_and_after_cues(self) -> None:
        for ident in ('STYLE', 'REGION'):
            with self.subTest(ident=ident):
                first = parse(cue(ident=ident))
                self.assertEqual(first.findings, [])
                self.assertEqual(first.cues[0].ident, ident)
                second = parse(cue('00:00.000', '00:01.000', 'one') + '\n\n' + cue('00:01.000', '00:02.000', 'hello', ident))
                self.assertEqual(second.findings, [])
                self.assertEqual(second.cues[1].ident, ident)
                self.assertEqual(verdict('hello', second.cues, anchor_cue=ident), 'found-at-anchor')

    def test_style_region_after_cues_are_not_silently_skipped(self) -> None:
        for ident in ('STYLE', 'REGION'):
            with self.subTest(ident=ident):
                result = parse(cue() + '\n\n' + ident + '\nbody')
                self.assertTrue(any('cue has no timing line' in finding for _, finding in result.findings))

    def test_note_prefix_word_is_a_cue_block(self) -> None:
        self.assertEqual(parse('NOTES').findings, [(3, 'cue has no timing line')])
    def test_block_without_timing_line(self) -> None:
        self.assertEqual(parse('abc\ntext').findings, [(3, 'cue has no timing line')])
    def test_repeated_identifier_reported_at_identifier_line(self) -> None:
        self.assertEqual(parse(cue() + '\n\n' + cue()).findings, [(7, 'repeated cue identifier')])
    def test_cue_without_identifier_ok(self) -> None:
        self.assertIsNone(parse('00:00.000 --> 00:01.000\nx').cues[0].ident)
    def test_two_cues_without_identifier_ok(self) -> None:
        self.assertEqual(parse('00:00.000 --> 00:01.000\nx\n\n00:01.000 --> 00:02.000\ny').findings, [])
    def test_timing_ok_with_hours(self) -> None:
        self.assertEqual(parse(cue('01:02:03.004', '01:02:04.000')).cues[0].start, 3723004)
    def test_long_hours_in_cue_and_time_anchor(self) -> None:
        hours = '1' + '0' * 5000
        result = parse(cue(hours + ':00:00.000', hours + ':00:02.000'))
        self.assertEqual(result.findings, [])
        self.assertEqual(result.cues[0].start, (10 ** 5000) * 3600000)
        quotes = find_quotes('"hello" [' + hours + ':00:01.000]')
        self.assertEqual(check_quotes(quotes, result.cues)[0].verdict, 'found-at-anchor')
    def test_timestamp_hour_conversion_matches_reference(self) -> None:
        for hours in ('00', '000000000000000000001', '1234567890123456789', '987654321012345678901234567'):
            with self.subTest(hours=hours):
                value, error = timestamp(hours + ':12:34.567')
                self.assertIsNone(error)
                self.assertEqual(value, ((int(hours) * 60 + 12) * 60 + 34) * 1000 + 567)

    def test_very_large_timestamp_hours_are_compared_without_timeout(self) -> None:
        hours = '9' * 100000
        result = parse(cue(hours + ':00:00.000', hours + ':00:01.000'))
        self.assertEqual(result.findings, [])
        self.assertEqual(result.cues[0].end - result.cues[0].start, 1000)

    def test_timing_ok_without_hours(self) -> None:
        self.assertEqual(parse(cue('02:03.004', '02:04.000')).cues[0].start, 123004)
    def test_timing_settings_after_end_ignored(self) -> None:
        self.assertEqual(parse(cue(end='00:02.000 align:start')).findings, [])
    def test_timing_end_equal_start(self) -> None:
        self.assertIn((4, 'end is not after start'), parse(cue(end='00:00.000')).findings)
    def test_timing_end_before_start(self) -> None:
        self.assertIn((4, 'end is not after start'), parse(cue('00:02.000', '00:01.000')).findings)
    def test_timing_start_before_previous_start(self) -> None:
        self.assertIn((8, 'start is earlier than the previous cue start'), parse(cue('00:02.000', '00:03.000') + '\n\n' + cue(ident='b')).findings)
    def test_timing_overlap_allowed(self) -> None:
        self.assertEqual(parse(cue() + '\n\n' + cue('00:01.000', '00:03.000', ident='b')).findings, [])
    def test_timing_minutes_above_59_start(self) -> None:
        self.assertIn((4, 'start minutes or seconds above 59'), parse(cue('60:00.000')).findings)
    def test_timing_seconds_above_59_end(self) -> None:
        self.assertIn((4, 'end minutes or seconds above 59'), parse(cue(end='00:60.000')).findings)
    def test_timing_two_digit_fraction(self) -> None:
        self.assertIn((4, 'start timestamp is not [HH:]MM:SS.mmm'), parse(cue('00:00.00')).findings)
    def test_timing_comma_instead_of_full_stop(self) -> None:
        self.assertIn((4, 'start timestamp is not [HH:]MM:SS.mmm'), parse(cue('00:00,000')).findings)
    def test_timing_bad_line_no_end(self) -> None:
        self.assertEqual(parse('a\n00:00.000 -->').findings, [(4, 'bad cue timing line')])
    def test_invalid_timestamp_cue_keeps_payload(self) -> None:
        self.assertEqual(parse(cue('bad')).cues[0].text, 'hello')
    def test_previous_start_uses_last_valid_start(self) -> None:
        result = parse(cue('00:02.000', '00:03.000') + '\n\n' + cue('bad', ident='b') + '\n\n' + cue('00:01.000', ident='c'))
        self.assertIn((12, 'start is earlier than the previous cue start'), result.findings)
    def test_tag_voice_removed(self) -> None:
        self.assertEqual(parse(cue(payload='<v Ava>hello')).cues[0].text, 'hello')
    def test_tag_class_and_close_removed(self) -> None:
        self.assertEqual(parse(cue(payload='<c.hint>hello</c>')).cues[0].text, 'hello')
    def test_tag_timestamp_removed(self) -> None:
        self.assertEqual(parse(cue(payload='<00:01.000>hello')).cues[0].text, 'hello')
    def test_payload_lines_joined_with_space(self) -> None:
        self.assertEqual(parse(cue(payload='hello\nworld')).cues[0].text, 'hello world')
    def test_wrapped_punctuation_and_hyphen_in_cue(self) -> None:
        for payload, expected in (('well-\nknown', 'well-known'), ('Hello\n, world', 'Hello, world')):
            with self.subTest(payload=payload):
                result = parse(cue(payload=payload))
                self.assertEqual(result.cues[0].text, payload.replace('\n', ' '))
                self.assertEqual(check_quotes([Quote(1, expected, None, None)], result.cues)[0].verdict, 'found')
                self.assertEqual(check_quotes([Quote(1, expected, None, '00:00.000')], result.cues)[0].verdict, 'found-at-anchor')

    def test_explicit_space_at_wrapped_boundary_is_preserved(self) -> None:
        result = parse(cue(payload='Wait-\n no'))
        self.assertEqual(check_quotes([Quote(1, 'Wait- no', None, None)], result.cues)[0].verdict, 'found')
        self.assertEqual(check_quotes([Quote(1, 'Wait-no', None, None)], result.cues)[0].verdict, 'not-found')

    def test_mixed_payload_line_boundaries_and_anchor_match(self) -> None:
        result = parse(cue(payload='well-\nknown\n, today'))
        for quote in ('well-known , today', 'well- known, today'):
            self.assertEqual(check_quotes([Quote(1, quote, 'a', None)], result.cues)[0].verdict, 'found-at-anchor')
            self.assertEqual(check_quotes([Quote(1, quote, None, '00:00.000')], result.cues)[0].verdict, 'found-at-anchor')

    def test_whitespace_collapsed(self) -> None:
        self.assertEqual(parse(cue(payload='  hello\t world  ')).cues[0].text, 'hello world')
    def test_no_case_folding(self) -> None:
        self.assertEqual(verdict('Hello', parse(cue()).cues), 'not-found')
    def test_entities_decoded(self) -> None:
        self.assertEqual(parse(cue(payload='&amp;')).cues[0].text, '&')

class QuoteTests(unittest.TestCase):
    def test_bad_or_overlong_cue_anchor_does_not_fall_back(self) -> None:
        for suffix in (' [cue: ]', ' [cue: missing', ' [cue : x]', ' [cue: ' + 'x' * 257 + ']'):
            with self.subTest(suffix=suffix):
                quotes = find_quotes('"hello"' + suffix)
                self.assertEqual(check_quotes(quotes, [Cue('other', 0, 1000, 'hello')])[0].verdict, 'anchor-invalid')

    def test_many_unterminated_cue_anchors_are_rejected(self) -> None:
        quotes = find_quotes(('"x"[cue: ' * 4000))
        self.assertEqual(len(quotes), 4000)
        self.assertTrue(all(q.anchor_invalid for q in quotes))

    def test_malformed_time_anchor_never_falls_back(self) -> None:
        for suffix in ('[00:01.00]', '[00::01.000]', '[00:01,000]', '[0:01.000]', '[00.01.000]', '[00.1.000]', '[00 :01.000]', '[00;01.000]', '[00:01]', '[00:01.000', '[00:01.000\nNext paragraph', '[00:01.000 next sentence', '[3:16]', '[1: 2024 study]', '[ 00:01.000]', '[' + '9' * 300 + ':01.000]'):
            with self.subTest(suffix=suffix):
                quotes = find_quotes('"hello" ' + suffix)
                self.assertEqual(check_quotes(quotes, [Cue('other', 10000, 11000, 'hello')])[0].verdict, 'anchor-invalid')

    def test_plain_numeric_citation_is_not_time_anchor(self) -> None:
        for citation in ('[1]', '[1.2]', '[source: 2024]'):
            quote = find_quotes('"hello" ' + citation)
            self.assertEqual(check_quotes(quote, [Cue('other', 10000, 11000, 'hello')])[0].verdict, 'found')

    def test_many_unterminated_time_anchors_are_bounded(self) -> None:
        quotes = find_quotes(('"hello" [' + '9' * 300 + '\n') * 1000)
        self.assertEqual(len(quotes), 1000)
        self.assertTrue(all(q.anchor_invalid for q in quotes))

    def test_long_cue_anchor_does_not_fall_back_to_full_transcript(self) -> None:
        ident = 'x' * 101
        cues = [Cue(ident, 0, 1000, 'wrong'), Cue('other', 1000, 2000, 'hello')]
        quotes = find_quotes('"hello" [cue: ' + ident + ']')
        self.assertEqual(quotes[0].anchor_cue, ident)
        self.assertEqual(check_quotes(quotes, cues)[0].verdict, 'anchor-mismatch')

    def test_quote_straight(self) -> None:
        self.assertEqual(find_quotes('"hello"')[0].text, 'hello')
    def test_quote_curly(self) -> None:
        self.assertEqual(find_quotes('“hello”')[0].text, 'hello')
    def test_two_quotes_one_line(self) -> None:
        self.assertEqual(len(find_quotes('"a" "b"')), 2)
    def test_quote_line_number(self) -> None:
        self.assertEqual(find_quotes('a\r\nb\r"c"')[0].line, 3)
    def test_empty_quote_skipped(self) -> None:
        self.assertEqual(find_quotes('" \t"'), [])
    def test_quote_does_not_cross_lines(self) -> None:
        self.assertEqual(find_quotes('"a\nb"'), [])
    def test_single_quotes_not_quotes(self) -> None:
        self.assertEqual(find_quotes("'a'"), [])
    def test_quote_whitespace_collapsed(self) -> None:
        self.assertEqual(find_quotes('" a\t b "')[0].text, 'a b')
    def test_anchor_cue_after_quote(self) -> None:
        self.assertEqual(find_quotes('"a" [cue: id]')[0].anchor_cue, 'id')
    def test_anchor_with_no_space(self) -> None:
        self.assertEqual(find_quotes('"a"[cue: id]')[0].anchor_cue, 'id')
    def test_anchor_time_hours_optional(self) -> None:
        self.assertEqual([q.anchor_time for q in find_quotes('"a" [01:02.003] "b" [00:01:02.003]')], ['01:02.003', '00:01:02.003'])
    def test_text_after_quote_is_not_an_anchor(self) -> None:
        self.assertIsNone(find_quotes('"a" text [cue: id]')[0].anchor_cue)


class VerdictTests(unittest.TestCase):
    def test_found_substring(self) -> None:
        self.assertEqual(verdict('ell', [Cue('a', 0, 2, 'hello')]), 'found')
    def test_not_found(self) -> None:
        self.assertEqual(verdict('no', [Cue('a', 0, 2, 'hello')]), 'not-found')
    def test_found_across_two_cues_without_anchor(self) -> None:
        self.assertEqual(verdict('hello world', [Cue('a', 0, 2, 'hello'), Cue('b', 2, 4, 'world')]), 'found')
    def test_unanchored_search_budget_fails_closed_and_caches_repeats(self) -> None:
        cues = [Cue('a', 0, 1000, 'hello world')]
        quotes = find_quotes('"hello" "hello" "world" "no"')
        with patch('transcript_quote_check.quotes.SEARCH_BUDGET', 16):
            results = check_quotes(quotes, cues)
        self.assertEqual([r.verdict for r in results], ['found', 'found', 'search-limit', 'search-limit'])
        self.assertEqual([r.passed for r in results], [True, True, False, False])

    def test_unanchored_search_limit_keeps_anchors_and_long_impossibilities(self) -> None:
        cues = [Cue('a', 0, 1000, 'hi')]
        quotes = find_quotes('"h" "longer" "hi" [cue: a]')
        with patch('transcript_quote_check.quotes.SEARCH_BUDGET', 0):
            results = check_quotes(quotes, cues)
        self.assertEqual([r.verdict for r in results], ['search-limit', 'not-found', 'found-at-anchor'])

    def test_time_anchor_budget_fails_closed_and_caches_repeats(self) -> None:
        cues = [Cue('a', 0, 2000, 'hello'), Cue('b', 3000, 4000, 'later')]
        quotes = find_quotes('"hello" [00:01.000] "hello" [00:01.000] "later" [00:03.000]')
        with patch('transcript_quote_check.quotes.TIME_CUE_BUDGET', 2):
            results = check_quotes(quotes, cues)
        self.assertEqual([r.verdict for r in results], ['found-at-anchor', 'found-at-anchor', 'search-limit'])
        self.assertEqual([r.passed for r in results], [True, True, False])

    def test_time_anchor_text_budget_fails_closed(self) -> None:
        cues = [Cue('a', 0, 2000, 'hello')]
        with patch('transcript_quote_check.quotes.TIME_TEXT_BUDGET', 1):
            result = check_quotes(find_quotes('"hello" [00:01.000]'), cues)[0]
        self.assertEqual((result.verdict, result.passed), ('search-limit', False))

    def test_cross_cue_punctuation_and_hyphen_boundaries(self) -> None:
        for left, right, quote in (('Hello', ', world', 'Hello, world'), ('well-', 'known', 'well-known')):
            with self.subTest(left=left):
                cues = [Cue('a', 0, 1000, left), Cue('b', 1000, 2000, right)]
                self.assertEqual(check_quotes([Quote(1, quote, None, None)], cues)[0].verdict, 'found')
                self.assertEqual(check_quotes([Quote(1, left + ' ' + right, None, None)], cues)[0].verdict, 'found')

    def test_mixed_cue_boundary_spacing_matches(self) -> None:
        cues = [Cue('a', 0, 1, 'well-'), Cue('b', 1, 2, 'known'), Cue('c', 2, 3, ', today')]
        for quote in ('well-known , today', 'well- known, today'):
            with self.subTest(quote=quote):
                self.assertEqual(check_quotes([Quote(1, quote, None, None)], cues)[0].verdict, 'found')

    def test_many_ambiguous_cue_boundaries_fail_closed(self) -> None:
        cues = [Cue(str(i), i, i + 1, 'a-') for i in range(10)]
        result = check_quotes([Quote(1, 'not present', None, None)], cues)[0]
        self.assertEqual((result.verdict, result.passed), ('search-limit', False))

    def test_many_distant_boundaries_do_not_block_local_quote(self) -> None:
        cues = [Cue(str(i), i, i + 1, 'a-') for i in range(9)] + [Cue('x', 9, 10, 'special-'), Cue('y', 10, 11, 'word')]
        self.assertEqual(check_quotes([Quote(1, 'special-word', None, None)], cues)[0].verdict, 'found')

    def test_repeated_cue_anchor_cached_and_separate_from_time_budget(self) -> None:
        cues = [Cue('a', 0, 1000, 'hello')]
        quotes = [Quote(1, 'hello', 'a', None), Quote(2, 'hello', 'a', None), Quote(3, 'hello', None, '00:00.000')]
        with patch('transcript_quote_check.quotes.CUE_TEXT_BUDGET', 10), patch('transcript_quote_check.quotes.TIME_TEXT_BUDGET', 10):
            self.assertEqual([r.verdict for r in check_quotes(quotes, cues)], ['found-at-anchor'] * 3)

    def test_dense_windows_spend_budget_without_copying_all_positions(self) -> None:
        cues = [Cue(str(i), i, i + 1, 'a-') for i in range(100)]
        with patch('transcript_quote_check.quotes.SEARCH_BUDGET', 310):
            result = check_quotes([Quote(1, 'missing' * 20, None, None)], cues)[0]
        self.assertEqual((result.verdict, result.passed), ('search-limit', False))

    def test_time_search_continues_after_ambiguous_active_cue(self) -> None:
        pieces = tuple('a-' for _ in range(10))
        cues = [Cue('a', 0, 1000, ' '.join(pieces), pieces, tuple(True for _ in range(9))), Cue('b', 0, 1000, 'hello')]
        self.assertEqual(check_quotes([Quote(1, 'hello', None, '00:00.000')], cues)[0].verdict, 'found-at-anchor')

    def test_payload_unicode_space_inside_lines_is_preserved(self) -> None:
        result = parse(cue(payload='foo\u2003\nbar'))
        self.assertEqual(result.cues[0].text, 'foo\u2003 bar')

    def test_unicode_whitespace_trimmed_at_outer_cue_edges(self) -> None:
        result = parse('00:00.000 --> 00:01.000\nhello\u2003\n\n00:01.000 --> 00:02.000\nworld')
        self.assertEqual(check_quotes([Quote(1, 'hello world', None, None)], result.cues)[0].verdict, 'found')

    def test_anchor_cue_found(self) -> None:
        self.assertEqual(verdict('hello', [Cue('a', 0, 2, 'hello')], 'a'), 'found-at-anchor')
    def test_cue_lookup_indexes_once_and_keeps_first_duplicate(self) -> None:
        class CountingCues(list):
            iterations = 0
            def __iter__(self):
                self.iterations += 1
                return super().__iter__()
        cues = CountingCues([Cue(str(i), 0, 1, 'yes') for i in range(2000)] + [Cue('0', 0, 1, 'no')])
        quotes = [Quote(i, 'yes', 'absent' + str(i), None) for i in range(2000)] + [Quote(2001, 'yes', '0', None)]
        results = check_quotes(quotes, cues)
        self.assertTrue(all(r.verdict == 'anchor-cue-missing' for r in results[:-1]))
        self.assertEqual(results[-1].verdict, 'found-at-anchor')
        self.assertLessEqual(cues.iterations, 2)

    def test_anchor_cue_missing(self) -> None:
        self.assertEqual(verdict('hello', [], 'a'), 'anchor-cue-missing')
    def test_anchor_cue_mismatch(self) -> None:
        self.assertEqual(verdict('no', [Cue('a', 0, 2, 'hello')], 'a'), 'anchor-mismatch')
    def test_anchor_cue_spanning_two_cues_fails(self) -> None:
        self.assertEqual(verdict('hello world', [Cue('a', 0, 2, 'hello'), Cue('b', 2, 4, 'world')], 'a'), 'anchor-mismatch')
    def test_anchor_time_found_in_active_cue(self) -> None:
        self.assertEqual(verdict('hello', [Cue('a', 0, 2000, 'hello')], anchor_time='00:01.000'), 'found-at-anchor')
    def test_anchor_time_boundaries_start_inclusive_end_exclusive(self) -> None:
        cues = [Cue('a', 1000, 2000, 'hello')]
        self.assertEqual(verdict('hello', cues, anchor_time='00:01.000'), 'found-at-anchor')
        self.assertEqual(verdict('hello', cues, anchor_time='00:02.000'), 'anchor-no-active-cue')
    def test_anchor_time_no_active_cue(self) -> None:
        self.assertEqual(verdict('hello', [], anchor_time='00:01.000'), 'anchor-no-active-cue')
    def test_anchor_time_mismatch(self) -> None:
        self.assertEqual(verdict('no', [Cue('a', 0, 2000, 'hello')], anchor_time='00:01.000'), 'anchor-mismatch')
    def test_anchor_time_overlapping_cues_any_active(self) -> None:
        self.assertEqual(verdict('yes', [Cue('a', 0, 2000, 'no'), Cue('b', 0, 2000, 'yes')], anchor_time='00:01.000'), 'found-at-anchor')
    def test_anchor_time_bad_minutes(self) -> None:
        self.assertEqual(verdict('x', [], anchor_time='60:00.000'), 'anchor-bad-time')
    def test_anchor_ignores_cue_with_invalid_timestamps(self) -> None:
        self.assertEqual(verdict('hello', [Cue('a', None, 2000, 'hello')], anchor_time='00:01.000'), 'anchor-no-active-cue')


class ReportTests(unittest.TestCase):
    def test_render_all_pass(self) -> None:
        out, code = render('t', 'b', Transcript([Cue(None, 0, 1, 'x')], []), [QuoteResult(3, True, 'found', 'x')])
        self.assertEqual((out, code), ('b:3: pass: found: "x"\nsummary: transcript valid (1 cues, 0 errors); quotes 1 (1 pass, 0 fail)\n', 0))
    def test_render_findings_then_quotes_then_summary(self) -> None:
        out, code = render('t', 'b', Transcript([], [(2, 'bad')]), [QuoteResult(1, False, 'not-found', 'x')])
        self.assertEqual((out, code), ('t:2: bad\nb:1: fail: not-found: "x"\nsummary: transcript invalid (0 cues, 1 errors); quotes 1 (0 pass, 1 fail)\n', 1))
    def test_render_zero_quotes_exit_0(self) -> None:
        self.assertEqual(render('t', 'b', Transcript([], []), [])[1], 0)
    def test_preview_truncated_to_40_with_dots(self) -> None:
        self.assertIn('"' + 'x' * 40 + '..."', render('t', 'b', Transcript([], []), [QuoteResult(1, True, 'found', 'x' * 41)])[0])
    def test_preview_escapes_control_and_quote_chars(self) -> None:
        self.assertIn(r'\n\x22', render('t', 'b', Transcript([], []), [QuoteResult(1, True, 'found', '\n"')])[0])
    def test_path_with_control_char_escaped(self) -> None:
        self.assertTrue(render('t\n', 'b', Transcript([], [(1, 'bad')]), [])[0].startswith(r't\n:1: bad'))


class CliTests(unittest.TestCase):
    def run_cli(self, args: List[str]) -> tuple:
        out, err = io.StringIO(), io.StringIO()
        code = main(args, out, err)
        return code, out.getvalue(), err.getvalue()
    def test_cli_good_exit_0(self) -> None:
        self.assertEqual(self.run_cli(['samples/good.md', 'samples/good.vtt']), (0, 'samples/good.md:3: pass: found-at-anchor: "Welcome to the Harbor Notes show."\nsamples/good.md:4: pass: found-at-anchor: "Water them every second morning."\nsamples/good.md:5: pass: found: "growing tomatoes on a balcony"\nsamples/good.md:5: pass: found: "Overlapping cues are fine."\nsummary: transcript valid (4 cues, 0 errors); quotes 4 (4 pass, 0 fail)\n', ''))
    def test_cli_fake_quote_exit_1(self) -> None:
        self.assertEqual(self.run_cli(['samples/fake-quote.md', 'samples/good.vtt']), (1, 'samples/fake-quote.md:3: pass: found: "Welcome to the Harbor Notes show."\nsamples/fake-quote.md:3: fail: not-found: "Use a bigger pot."\nsummary: transcript valid (4 cues, 0 errors); quotes 2 (1 pass, 1 fail)\n', ''))
    def test_cli_wrong_cue_exit_1(self) -> None:
        self.assertEqual(self.run_cli(['samples/wrong-cue.md', 'samples/good.vtt']), (1, 'samples/wrong-cue.md:3: fail: anchor-mismatch: "growing tomatoes on a balcony"\nsamples/wrong-cue.md:4: fail: anchor-cue-missing: "Welcome to the Harbor Notes show."\nsamples/wrong-cue.md:5: fail: anchor-no-active-cue: "Water them every second morning."\nsummary: transcript valid (4 cues, 0 errors); quotes 3 (0 pass, 3 fail)\n', ''))
    def test_cli_bad_time_exit_1(self) -> None:
        self.assertEqual(self.run_cli(['samples/bad-time.md', 'samples/bad-time.vtt']), (1, 'samples/bad-time.vtt:8: end is not after start\nsamples/bad-time.vtt:12: start is earlier than the previous cue start\nsamples/bad-time.vtt:16: start minutes or seconds above 59\nsamples/bad-time.vtt:20: start timestamp is not [HH:]MM:SS.mmm\nsamples/bad-time.md:3: pass: found: "Hello there."\nsummary: transcript invalid (5 cues, 4 errors); quotes 1 (1 pass, 0 fail)\n', ''))
    def test_cli_no_args(self) -> None:
        self.assertEqual(self.run_cli([]), (2, '', 'error: expected BRIEFING and TRANSCRIPT paths\n'))
    def test_cli_one_path(self) -> None:
        self.assertEqual(self.run_cli(['x']), (2, '', 'error: expected BRIEFING and TRANSCRIPT paths\n'))
    def test_cli_three_paths(self) -> None:
        self.assertEqual(self.run_cli(['a', 'b', 'c']), (2, '', 'error: expected BRIEFING and TRANSCRIPT paths\n'))
    def test_cli_dash_path(self) -> None:
        self.assertEqual(self.run_cli(['a', '-b']), (2, '', 'error: unknown option\n'))
    def test_cli_missing_file(self) -> None:
        self.assertEqual(self.run_cli(['missing', 'missing']), (2, '', 'error: cannot read file\n'))
    def test_cli_briefing_read_first(self) -> None:
        with patch('transcript_quote_check.cli.read_text', side_effect=InputError('file is too large')) as reader:
            self.assertEqual(self.run_cli(['brief', 'transcript'])[2], 'error: file is too large\n')
            reader.assert_called_once_with('brief')
    def test_cli_empty_stdout_on_error(self) -> None:
        with patch('transcript_quote_check.cli.read_text', side_effect=['ok', InputError('cannot read file')]):
            self.assertEqual(self.run_cli(['a', 'b']), (2, '', 'error: cannot read file\n'))
