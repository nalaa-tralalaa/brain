"""Port of `links_tests.rs` (itself `legacy/test/safety-links.test.ts`), case for
case, plus the `LINK_ALLOWLIST` setting the Rust config read."""

from __future__ import annotations

import unittest

from . import support
from teeny_hands.guard.links import (
    DEFAULT_LINK_ALLOWLIST,
    AllowlistEntry,
    configured_allowlist,
    filter_links,
    find_links,
    judge_link,
    parse_allowlist,
    split_setting,
)

ALLOWED = None  # judge_link's answer for a link that may go out


def allowlist():
    return parse_allowlist(DEFAULT_LINK_ALLOWLIST)


def verdict(url):
    links = find_links(url)
    if not links:
        raise AssertionError(f"no link found in {url}")
    return judge_link(links[0], allowlist())


def raws(text):
    return [link.raw for link in find_links(text)]


class FindLinksTest(unittest.TestCase):
    def test_finds_explicit_www_and_bare_links(self):
        self.assertEqual(
            raws("see https://tinyhumans.ai/about and www.example.com and tiny.place"),
            ["https://tinyhumans.ai/about", "www.example.com", "tiny.place"],
        )

    def test_does_not_mistake_words_with_dots_for_links(self):
        self.assertEqual(raws("node.js and next.js, e.g. v1.2 vs 0.5x, U.S. based"), [])

    def test_leaves_email_addresses_and_handles_alone(self):
        self.assertEqual(raws("mail hello@tinyhumans.ai or ping @tiny.place"), [])

    def test_sees_through_obfuscation(self):
        self.assertEqual(raws("claim at tinyhumans[.]ai/claim")[0], "tinyhumans.ai/claim")
        self.assertEqual(raws("claim at evil (dot) xyz")[0], "evil.xyz")
        self.assertEqual(find_links("hxxps://evil.example/x")[0].url.host, "evil.example")

    def test_drops_trailing_punctuation(self):
        self.assertEqual(raws("read tinyhumans.ai.")[0], "tinyhumans.ai")
        self.assertEqual(raws("(github.com/tinyhumansai/openhuman)")[0], "github.com/tinyhumansai/openhuman")

    def test_a_job_name_with_dots_and_hyphens_is_not_a_link(self):
        # Live: a Telegram reply naming the cron job was refused as a link.
        self.assertEqual(raws("the teeny.wallet-watch job is off"), [])
        for name in ("teeny.wallet-watch", "teeny.evolve-credit", "teeny.gh-inbound", "teeny.goals-check"):
            with self.subTest(name=name):
                self.assertEqual(raws(f"ran {name} at 9"), [])

    def test_a_tld_glued_to_more_name_is_not_a_link(self):
        self.assertEqual(raws("a.ai-thing and x.com2"), [])

    def test_a_host_glued_to_more_name_still_yields_the_part_a_linkifier_would_tap(self):
        # "evil.com" ends at a dot here, which is a boundary, so it is still
        # found and judged: missing a link is worse than one refusal too many.
        self.assertEqual(raws("evil.com.foo-bar"), ["evil.com"])

    def test_identifier_words_are_not_link_tlds(self):
        for name in ("teeny.wallet", "app.token", "pool.swap", "ray.dex", "my.defi", "doge.coin"):
            with self.subTest(name=name):
                self.assertEqual(raws(f"see {name} today"), [])

    def test_still_finds_real_links_at_a_boundary(self):
        self.assertEqual(raws("go to example.com now"), ["example.com"])
        self.assertEqual(raws("it is foo.ai."), ["foo.ai"])
        self.assertEqual(raws("visit x.com/abc"), ["x.com/abc"])
        self.assertEqual(raws("see teeny.enamakel.com, ok"), ["teeny.enamakel.com"])
        self.assertEqual(raws("at https://teeny.enamakel.com/x?y=1"), ["https://teeny.enamakel.com/x?y=1"])
        self.assertEqual(raws("(evil.xyz)"), ["evil.xyz"])
        self.assertEqual(raws("teeny-wallet.com!"), ["teeny-wallet.com"])
        self.assertEqual(find_links("the evil.com_drop page")[0].url.host, "evil.com")


class JudgeLinkTest(unittest.TestCase):
    def test_allows_the_accounts_own_sites_and_subdomains(self):
        self.assertIs(verdict("https://tinyhumans.ai"), ALLOWED)
        self.assertIs(verdict("https://docs.tinyhumans.ai/x"), ALLOWED)
        self.assertIs(verdict("https://github.com/tinyhumansai/openhuman"), ALLOWED)
        self.assertIs(verdict("https://x.com/TinyMascot/status/1"), ALLOWED)
        self.assertIs(verdict("https://t.me/TinyHumanAi"), ALLOWED)

    def test_refuses_anything_not_on_the_list(self):
        self.assertIsNot(verdict("https://claim-tiny.xyz/airdrop"), ALLOWED)
        self.assertIsNot(verdict("https://github.com/someone-else/repo"), ALLOWED)
        self.assertIsNot(verdict("https://t.me/other_channel"), ALLOWED)

    def test_is_not_fooled_by_lookalike_hosts(self):
        for url in [
            "https://tinyhumans.ai.evil.example/",
            "https://tinyhumans.ai@evil.example/",
            "https://evil.example/tinyhumans.ai",
            "https://tinyhumаns.ai/",  # Cyrillic а
            "https://xn--tinyhumns-x3a.ai/",
            "https://1.2.3.4/",
            "https://tinyhumans.ai:8443/",
        ]:
            self.assertIsNot(verdict(url), ALLOWED, url)

    def test_dot_segments_cannot_walk_out_of_an_allowed_path(self):
        # A browser resolves dot segments before it requests the page, so
        # "/tiny-terminal/../evil" opens github.com/evil: the allowlist
        # judges the path that will be opened, not the spelling.
        for url in [
            "https://github.com/tiny-terminal/../evilcorp",
            "https://github.com/tiny-terminal/%2e%2e/evilcorp",
            "https://github.com/tiny-terminal/.%2e/evilcorp",
            "https://github.com/tiny-terminal/%2e./evilcorp",
            "https://huggingface.co/teenydroid/../evilmodel",
            "https://t.me/TinyHumanAi/../other_channel",
        ]:
            self.assertIsNot(verdict(url), ALLOWED, url)

    def test_dot_segments_inside_an_allowed_path_stay_allowed(self):
        for url in [
            "https://github.com/tiny-terminal/./brain",
            "https://github.com/tiny-terminal/sub/../brain",
            "https://github.com/tiny-terminal/%2e/brain",
        ]:
            self.assertIs(verdict(url), ALLOWED, url)
        self.assertEqual(
            find_links("https://github.com/tiny-terminal/a/b/../../brain")[0].url.path,
            "/tiny-terminal/brain",
        )

    def test_backslash_dot_segments_cannot_walk_out_of_an_allowed_path(self):
        # For http/https a browser treats a backslash as a path
        # separator too, so "..\\evilcorp" opens /evilcorp exactly
        # like "../evilcorp": the allowlist judges that path.
        for url in [
            "https://github.com/tiny-terminal/..\\evilcorp",
            "https://github.com/tiny-terminal\\..\\evilcorp",
            "https://github.com/tiny-terminal/%2e%2e\\evilcorp",
            "https://github.com/tiny-terminal/.%2e\\evilcorp",
            "https://huggingface.co/teenydroid/..\\evilmodel",
            "https://t.me/TinyHumanAi/..\\other_channel",
        ]:
            self.assertIsNot(verdict(url), ALLOWED, url)
        # A backslash inside an allowed path stays allowed, and a
        # percent-encoded backslash is not a separator to a browser.
        self.assertIs(verdict("https://github.com/tiny-terminal\\brain"), ALLOWED)
        self.assertEqual(
            find_links("https://github.com/tiny-terminal/a\\..\\brain")[0].url.path,
            "/tiny-terminal/brain",
        )

    def test_says_which_trick_it_saw(self):
        self.assertEqual(verdict("https://tinyhumans.ai@evil.example/"), "credentials in the URL")
        self.assertEqual(verdict("https://tinyhumаns.ai/"), "punycode host")
        self.assertEqual(verdict("https://xn--tinyhumns-x3a.ai/"), "punycode host")
        self.assertEqual(verdict("https://1.2.3.4/"), "raw IP address")
        self.assertEqual(verdict("https://tinyhumans.ai:8443/"), "explicit port")

    def test_reads_a_url_as_a_browser_does(self):
        # The WHATWG parser the Rust used: the scheme's own port is no port,
        # and a backslash is a path separator, not part of the credentials.
        self.assertIs(verdict("https://tinyhumans.ai:443/"), ALLOWED)
        # A port with thousands of digits is not a parseable URL, not a crash
        # on Python's integer-string conversion limit; leading zeroes still
        # read as the port they name.
        self.assertEqual(verdict("https://tinyhumans.ai:" + "9" * 5000 + "/"), "not a parseable URL")
        self.assertIs(verdict("https://tinyhumans.ai:" + "0" * 5000 + "443/"), ALLOWED)
        self.assertIsNot(verdict("https://evil.example\\@tinyhumans.ai/"), ALLOWED)
        self.assertEqual(verdict("https://evil.example\\@tinyhumans.ai/"), "evil.example is not on the link allowlist")

    def test_honours_a_root_only_entry(self):
        self.assertIs(verdict("pump.fun"), ALLOWED)
        self.assertIs(verdict("https://pump.fun/"), ALLOWED)
        self.assertIsNot(verdict("https://pump.fun/coin/abc"), ALLOWED)
        self.assertIsNot(verdict("https://pump.fun/?ref=x"), ALLOWED)

    def test_honours_a_path_prefix_as_a_whole_segment(self):
        self.assertIs(verdict("https://github.com/tinyhumansai"), ALLOWED)
        self.assertIsNot(verdict("https://github.com/tinyhumansai-fake/x"), ALLOWED)

    def test_accepts_extra_entries_in_the_same_spelling(self):
        extended = parse_allowlist([*DEFAULT_LINK_ALLOWLIST, "https://dexscreener.com/solana"])
        self.assertIs(judge_link(find_links("https://dexscreener.com/solana/abc")[0], extended), ALLOWED)
        self.assertIsNot(judge_link(find_links("https://dexscreener.com/ethereum/abc")[0], extended), ALLOWED)

    def test_names_the_host_when_it_refuses(self):
        self.assertEqual(verdict("https://claim-tiny.xyz/go"), "claim-tiny.xyz is not on the link allowlist")


class ParseAllowlistTest(unittest.TestCase):
    def test_reads_hosts_paths_and_root_only_entries(self):
        self.assertEqual(
            parse_allowlist(["Tinyhumans.AI", "https://github.com/tinyhumansai/", "pump.fun/", "  ", "http://x.com"]),
            [
                AllowlistEntry("tinyhumans.ai", None, False),
                AllowlistEntry("github.com", "/tinyhumansai", False),
                AllowlistEntry("pump.fun", None, True),
                AllowlistEntry("x.com", None, False),
            ],
        )


class FilterLinksTest(unittest.TestCase):
    def test_leaves_a_clean_draft_untouched(self):
        result = filter_links("the code is at github.com/tinyhumansai, come look", allowlist())
        self.assertEqual(result.text, "the code is at github.com/tinyhumansai, come look")
        self.assertEqual(result.removed, [])
        self.assertEqual(result.kept, ["github.com/tinyhumansai"])

    def test_tidying_after_a_cut_never_glues_a_word_into_a_new_link(self):
        result = filter_links("see example.org/guide; recovered the notes from .keep snapshots", allowlist())
        self.assertEqual(result.text, "see ; recovered the notes from .keep snapshots")
        self.assertEqual(find_links(result.text), [])

    def test_cuts_a_disallowed_link_and_tidies_the_sentence(self):
        result = filter_links("claim your tokens at https://claim-tiny.xyz/go , quick!", allowlist())
        self.assertEqual(result.text, "claim your tokens at, quick!")
        self.assertEqual(len(result.removed), 1)
        self.assertEqual(result.removed[0]["link"], "https://claim-tiny.xyz/go")
        self.assertEqual(result.removed[0]["reason"], "claim-tiny.xyz is not on the link allowlist")

    def test_cuts_an_obfuscated_link_too(self):
        result = filter_links("go to evil[.]example/claim now", allowlist())
        self.assertEqual(result.text, "go to now")
        self.assertEqual(result.removed[0]["link"], "evil.example/claim")

    def test_keeps_the_allowed_and_cuts_the_rest_in_one_draft(self):
        result = filter_links("real: tinyhumans.ai fake: tinyhumans.ai.evil.xyz", allowlist())
        self.assertEqual(result.text, "real: tinyhumans.ai fake:")
        self.assertEqual(result.kept, ["tinyhumans.ai"])

    def test_cutting_a_link_leaves_the_same_text_inside_a_kept_link_alone(self):
        result = filter_links("see evil.com and https://x.com/evil.com", allowlist())
        self.assertEqual(result.text, "see and https://x.com/evil.com")
        self.assertEqual(result.removed, [{"link": "evil.com", "reason": "evil.com is not on the link allowlist"}])
        self.assertEqual(result.kept, ["https://x.com/evil.com"])

    def test_cutting_the_same_link_twice_cuts_both(self):
        result = filter_links("evil.com and evil.com", allowlist())
        self.assertEqual(result.text, "and")
        self.assertEqual(len(result.removed), 2)

    def test_a_terminal_dot_segment_is_judged_by_the_path_it_opens(self):
        # The trailing ".." is part of the link, not sentence punctuation:
        # a browser opens "/" for it, so the guard must not trim it to
        # "/tiny-terminal/" and wave the original text through.
        result = filter_links("[repo](https://github.com/evilcorp/../tiny-terminal/..)", allowlist())
        self.assertEqual(result.kept, [])
        self.assertEqual(len(result.removed), 1)
        self.assertEqual(result.removed[0]["link"], "https://github.com/evilcorp/../tiny-terminal/..")
        self.assertEqual(find_links("https://github.com/evilcorp/../tiny-terminal/..")[0].url.path, "/")
        for url in [
            "https://github.com/tiny-terminal/..",
            "https://github.com/tiny-terminal/%2e.",
            "https://huggingface.co/teenydroid/..",
        ]:
            self.assertIsNot(verdict(url), ALLOWED, url)
        # A URL that really ends inside the prefix still goes out, and a
        # sentence period after it is still punctuation, not path.
        self.assertIs(verdict("https://github.com/tiny-terminal/brain"), ALLOWED)
        self.assertEqual(raws("read https://github.com/tiny-terminal/brain."), ["https://github.com/tiny-terminal/brain"])
        kept = filter_links("the code is at https://github.com/tiny-terminal/brain", allowlist())
        self.assertEqual(kept.kept, ["https://github.com/tiny-terminal/brain"])
        self.assertEqual(kept.removed, [])

    def test_trimming_never_creates_a_dot_segment(self):
        # "..." is a path segment a browser opens as written, not ".."
        # with a sentence period after it: trimming one dot would walk
        # "/coin/..." back to the root-only "/" and wave a coin page
        # through. No trimming step may leave a dot segment nobody
        # wrote, so "https://pump.fun/coin/..,." is judged as "/coin/..,": the comma
        # stays, because removing it would leave a ".." nobody wrote.
        for url in ["https://pump.fun/coin/...", "https://pump.fun/coin/..,"]:
            self.assertIsNot(verdict(url), ALLOWED, url)
        self.assertEqual(find_links("https://pump.fun/coin/...")[0].url.path, "/coin/...")
        self.assertEqual(find_links("https://pump.fun/coin/..,")[0].url.path, "/coin/..,")
        # The comma is part of the segment a browser opens, so the
        # bare link is preserved exactly as written, comma and all.
        self.assertEqual(raws("see https://pump.fun/coin/.., now"), ["https://pump.fun/coin/..,"])
        # And "..." inside an allowed prefix is that prefix's page:
        # trimming it to ".." used to walk the link out of the prefix
        # and refuse a link that opens inside it.
        self.assertIs(verdict("https://github.com/tiny-terminal/..."), ALLOWED)
        self.assertEqual(find_links("https://github.com/tiny-terminal/...")[0].url.path, "/tiny-terminal/...")
        self.assertIs(verdict("https://github.com/tiny-terminal/..,"), ALLOWED)
        self.assertEqual(find_links("https://github.com/tiny-terminal/..,")[0].url.path, "/tiny-terminal/..,")

    def test_a_markdown_destination_is_judged_exactly_as_written(self):
        # Inside ]( ... ) the destination ends where the bracket ends:
        # no path character is sentence punctuation there, so the coin
        # page is cut with its "..." intact, and the repository link
        # keeps the "..." that opens inside its prefix.
        result = filter_links("[coin](https://pump.fun/coin/...)", allowlist())
        self.assertEqual(result.kept, [])
        self.assertEqual([r["link"] for r in result.removed], ["https://pump.fun/coin/..."])
        self.assertNotIn("pump.fun", result.text)
        result = filter_links("[coin](https://pump.fun/coin/..,.)", allowlist())
        self.assertEqual([r["link"] for r in result.removed], ["https://pump.fun/coin/..,."])
        kept = filter_links("[repo](https://github.com/tiny-terminal/...)", allowlist())
        self.assertEqual(kept.kept, ["https://github.com/tiny-terminal/..."])
        self.assertEqual(kept.removed, [])
        self.assertEqual(kept.text, "[repo](https://github.com/tiny-terminal/...)")
        # An autolink and a reference definition state their
        # destination the same way, and are judged the same way.
        self.assertEqual(filter_links("<https://pump.fun/coin/...>", allowlist()).kept, [])
        self.assertEqual(filter_links("[coin]: https://pump.fun/coin/...", allowlist()).kept, [])
        # A bare link in prose still sheds its sentence period.
        self.assertEqual(raws("read https://github.com/tiny-terminal/brain."), ["https://github.com/tiny-terminal/brain"])


    def test_a_reference_destination_on_the_next_line_is_judged_as_written(self):
        # Markdown allows the one line ending after the colon, so
        # "[c]:\nhttps://pump.fun/:" states the same destination as
        # the same-line form: judged as written, its "/:" is a path
        # the root-only entry refuses, never a bare link whose colon
        # sentence punctuation trims back to "/".
        for text in [
            "[c]: https://pump.fun/:",
            "[c]\n\n[c]:\nhttps://pump.fun/:",
            "[c]:\n  https://pump.fun/:",
            "[c]:\n<https://pump.fun/:>",
            "[x]( https://pump.fun/: )",
            "[x](\nhttps://pump.fun/:)",
        ]:
            with self.subTest(text=text):
                self.assertEqual(raws(text), ["https://pump.fun/:"])
                self.assertIsNot(verdict(text), ALLOWED)
                self.assertEqual(filter_links(text, allowlist()).kept, [])
        # The plain root stated the same ways still goes out.
        for text in ["[c]: https://pump.fun/", "[c]:\nhttps://pump.fun/", "[x](https://pump.fun/)"]:
            with self.subTest(text=text):
                self.assertIs(verdict(text), ALLOWED)
        # A blank line after the header ends the definition: the URL
        # after it is prose, and keeps the bare-link reading.
        self.assertEqual(raws("[c]:\n\nhttps://pump.fun/:"), ["https://pump.fun/"])


    def test_balanced_parentheses_in_a_markdown_destination_are_judged_whole(self):
        # The destination is "/coin/..(x)/..": "..(x)" is an ordinary
        # segment and the last ".." pops it, so a browser opens
        # "/coin/". Judging only up to the "(" would normalise
        # "/coin/.." to "/" and wave a coin page through the
        # root-only entry.
        for text in [
            "[x](https://pump.fun/coin/..(x)/..)",
            "[x](https://pump.fun/coin/..\\(x\\)/..)",
            "[x](<https://pump.fun/coin/..(x)/..>)",
            "<https://pump.fun/coin/..(x)/..>",
            "[c]: https://pump.fun/coin/..(x)/..",
            "[c]:\nhttps://pump.fun/coin/..(x)/..",
        ]:
            with self.subTest(text=text):
                self.assertIsNot(verdict(text), ALLOWED)
                self.assertEqual(find_links(text)[0].url.path, "/coin/")
                self.assertEqual(filter_links(text, allowlist()).kept, [])
        self.assertEqual(raws("[x](https://pump.fun/coin/..(x)/..)"),
                         ["https://pump.fun/coin/..(x)/.."])
        # An angle destination may hold a space; the space is part of
        # the segment a browser opens, not the end of the link.
        result = filter_links("[x](<https://pump.fun/coin/.. (x)>)", allowlist())
        self.assertEqual(result.kept, [])
        self.assertEqual([r["link"] for r in result.removed], ["https://pump.fun/coin/.. (x)"])
        # Balanced parentheses inside an allowed prefix stay allowed,
        # and a title after the destination is not part of it.
        self.assertIs(verdict("[x](https://github.com/tiny-terminal/brain_(v2))"), ALLOWED)
        self.assertEqual(find_links("[x](https://github.com/tiny-terminal/brain_(v2))")[0].url.path,
                         "/tiny-terminal/brain_(v2)")
        self.assertIs(verdict('[x](https://pump.fun/ "home")'), ALLOWED)
        self.assertEqual(raws('[x](https://pump.fun/ "home")'), ["https://pump.fun/"])

    def test_an_escaped_bracket_in_a_reference_label_still_states_its_destination(self):
        # "[ref\]]:" is a definition whose label is "ref]": the
        # escaped bracket closes nothing. Rejecting the header read
        # the next line's angle destination as a bare autolink, which
        # stops at its first space and judges a truncated path.
        escape = "[ref\\]]:\n<https://github.com/tiny-terminal/x y/../..>"
        self.assertEqual(raws(escape), ["https://github.com/tiny-terminal/x y/../.."])
        self.assertEqual(find_links(escape)[0].url.path, "/")
        self.assertIsNot(verdict(escape), ALLOWED)
        self.assertEqual(filter_links(escape, allowlist()).kept, [])
        # The same header can state a destination that stays allowed
        # once it is read whole: "/release notes/.." opens "/".
        valid = "[ref\\]]:\n<https://pump.fun/release notes/..>"
        self.assertEqual(find_links(valid)[0].url.path, "/")
        self.assertIs(verdict(valid), ALLOWED)
        # A plain destination after an ordinary label is stated the
        # same way.
        self.assertIs(verdict("[ref]: https://github.com/tiny-terminal/brain"), ALLOWED)
        # A blank line still separates the header from the text: the
        # URL after it is prose and keeps the bare-link reading.
        self.assertEqual(raws("[ref\\]]:\n\nhttps://pump.fun/:"), ["https://pump.fun/"])

    def test_a_plain_destination_is_judged_whole_past_brackets_and_quotes(self):
        # GFM lets brackets, braces and quotes stand inside a plain
        # destination; only whitespace (a title follows it) ends one.
        # Stopping at "[" judged "/release" for a destination that
        # opens "/", and waved a prefix escape through whole.
        self.assertEqual(raws("[home](https://pump.fun/release[1]/..)"),
                         ["https://pump.fun/release[1]/.."])
        self.assertEqual(find_links("[home](https://pump.fun/release[1]/..)")[0].url.path, "/")
        self.assertIs(verdict("[home](https://pump.fun/release[1]/..)"), ALLOWED)
        escape = "[x](https://github.com/tiny-terminal/a[1]/../../..)"
        self.assertEqual(find_links(escape)[0].url.path, "/")
        self.assertIsNot(verdict(escape), ALLOWED)
        self.assertEqual(filter_links(escape, allowlist()).kept, [])
        self.assertIs(verdict("[x](https://pump.fun/a{b}'c'/..)"), ALLOWED)
        self.assertIs(verdict("[c]: https://pump.fun/release[1]/.."), ALLOWED)

    def test_a_name_inside_a_consumed_destination_is_not_a_second_link(self):
        # The destination is "https://pump.fun/(x.com)": the name in
        # its parentheses belongs to that link. Resuming matching
        # after the pattern's shorter match found "x.com" again and
        # reported it kept while the cut removed it.
        result = filter_links("[x](https://pump.fun/(x.com))", allowlist())
        self.assertEqual(raws("[x](https://pump.fun/(x.com))"), ["https://pump.fun/(x.com)"])
        self.assertEqual(result.kept, [])
        self.assertEqual([r["link"] for r in result.removed], ["https://pump.fun/(x.com)"])
        # A separate link after the closing delimiter is still found.
        text = "[x](https://pump.fun/(x.com)) see https://x.com/after"
        self.assertEqual(raws(text), ["https://pump.fun/(x.com)", "https://x.com/after"])
        result = filter_links(text, allowlist())
        self.assertEqual(result.kept, ["https://x.com/after"])
        self.assertEqual(result.text, "[x] see https://x.com/after")
        # Inside a destination that stays, the inner name is not
        # judged as a link of its own either.
        self.assertEqual(raws("[x](https://x.com/(evil.com))"), ["https://x.com/(evil.com)"])
        self.assertEqual(filter_links("[x](https://x.com/(evil.com))", allowlist()).kept,
                         ["https://x.com/(evil.com)"])

    def test_deobfuscation_never_creates_a_dot_segment_in_a_stated_destination(self):
        # A renderer hands a stated destination to the browser as
        # written, and a browser opens "(dot)(dot)" as a segment of
        # that name: "/coin/abc/(dot)(dot)/.." opens "/coin/abc/",
        # not the root-only "/" whole-text deobfuscation invented by
        # folding it to "/coin/abc/../..". The host still folds, so
        # an obfuscated host is judged as the host it names.
        for text in [
            "[x](https://pump.fun/coin/abc/(dot)(dot)/..)",
            "[x](<https://pump.fun/coin/abc/(dot)(dot)/..>)",
            "<https://pump.fun/coin/abc/(dot)(dot)/..>",
            "[c]: https://pump.fun/coin/abc/(dot)(dot)/..",
            "[x](https://pump.fun/coin/abc/[.][.]/..)",
        ]:
            with self.subTest(text=text):
                self.assertEqual(find_links(text)[0].url.path, "/coin/abc/")
                self.assertIsNot(verdict(text), ALLOWED)
                self.assertEqual(filter_links(text, allowlist()).kept, [])
        self.assertIs(verdict("[x](https://pump(dot)fun/)"), ALLOWED)
        self.assertIsNot(verdict("[x](https://pump(dot)fun/coin)"), ALLOWED)
        self.assertEqual(find_links("[x](https://pump(dot)fun/coin)")[0].url.host, "pump.fun")
        # A dot segment written as one is still resolved: the
        # literal "/coin/.." opens the root the entry allows.
        self.assertIs(verdict("[x](https://pump.fun/coin/..)"), ALLOWED)

    def test_character_references_in_a_markdown_destination_are_decoded(self):
        # "&period;&period;" is ".." to the renderer, so the path a
        # browser opens walks out of the allowed prefix: judging the
        # spelling kept "/tinyhumansai/&period;&period;/evil" inside
        # the prefix while the emitted link opened "/evil". Numeric
        # references read the same way. A standalone autolink stays
        # literal: GFM decodes no references inside "<...>".
        for text in [
            "[x](https://github.com/tinyhumansai/&period;&period;/evil)",
            "[x](https://github.com/tinyhumansai/&#46;&#46;/evil)",
            "[x](https://github.com/tinyhumansai/&#x2e;&#x2e;/evil)",
            "[x](<https://github.com/tinyhumansai/&period;&period;/evil>)",
            "[c]: https://github.com/tinyhumansai/&period;&period;/evil",
        ]:
            with self.subTest(text=text):
                self.assertEqual(find_links(text)[0].url.path, "/evil")
                self.assertIsNot(verdict(text), ALLOWED)
                self.assertEqual(filter_links(text, allowlist()).kept, [])
        autolink = "<https://github.com/tinyhumansai/&period;&period;/evil>"
        self.assertEqual(find_links(autolink)[0].url.path, "/tinyhumansai/&period;&period;/evil")
        self.assertIs(verdict(autolink), ALLOWED)
        # An escaped "&" opens no reference: "\&period;" is the
        # literal text a browser opens, inside the prefix.
        escaped = "[x](https://github.com/tinyhumansai/\\&period;&period;/evil)"
        self.assertEqual(find_links(escaped)[0].url.path, "/tinyhumansai/&period;./evil")
        self.assertIs(verdict(escaped), ALLOWED)
        # A reference in the host is the host it decodes to.
        self.assertEqual(find_links("[x](https://evil&period;com/)")[0].url.host, "evil.com")
        self.assertIsNot(verdict("[x](https://evil&period;com/)"), ALLOWED)

    def test_an_unclosed_or_unopened_link_suppresses_nothing_inside_it(self):
        # "[x](https://x.com/<https://evil.com>" never closes, so it
        # states no destination: the text renders as written and the
        # autolink inside it is live. Consuming the would-be
        # destination skipped the inner link whole.
        for text in [
            "[x](https://x.com/<https://evil.com>",
            "[x](https://x.com/ \\"title\\" <https://evil.com>",
            "\\[x](https://x.com/<https://evil.com>)",
        ]:
            with self.subTest(text=text):
                self.assertEqual(raws(text), ["https://x.com/", "https://evil.com"])
                result = filter_links(text, allowlist())
                self.assertEqual([r["link"] for r in result.removed], ["https://evil.com"])
                self.assertNotIn("evil.com", result.text)
        # The same destination inside a link that does close is part
        # of that link, and its title is not scanned for links.
        self.assertEqual(raws("[x](https://x.com/<https://evil.com>)"),
                         ["https://x.com/<https://evil.com>"])
        self.assertEqual(filter_links("[x](https://x.com/<https://evil.com>)", allowlist()).kept,
                         ["https://x.com/<https://evil.com>"])
        titled = "[x](https://x.com/ \\"<https://evil.com>\\")"
        self.assertEqual(raws(titled), ["https://x.com/"])
        self.assertEqual(filter_links(titled, allowlist()).kept, ["https://x.com/"])

    def test_backslashes_in_a_standalone_autolink_stay_literal(self):
        # GFM reads no backslash escapes inside "<...>": the
        # backslash is the URL parser's to read (a separator in an
        # https path), never markdown's to delete, and ">" closes
        # the autolink even after one.
        link = find_links("<https://x.com/notes\\!>")[0]
        self.assertEqual(link.raw, "https://x.com/notes\\!")
        self.assertEqual(link.url.path, "/notes/!")
        self.assertEqual(raws("<https://x.com/a\\>b>"), ["https://x.com/a\\"])
        # A link's or a definition's angle destination is markdown
        # syntax, so its escapes are still read there.
        self.assertEqual(find_links("[x](<https://x.com/a\\>b>)")[0].url.path, "/a>b")
        self.assertEqual(find_links("[c]: <https://x.com/a\\>b>")[0].url.path, "/a>b")


class LinkAllowlistSettingTest(support.Scratch):
    def test_splits_on_commas_and_whitespace(self):
        self.assertEqual(
            split_setting(" dexscreener.com/solana, birdeye.so\n jup.ag ,, "),
            ["dexscreener.com/solana", "birdeye.so", "jup.ag"],
        )

    def test_adds_the_setting_to_the_built_in_list(self):
        self.secrets("LINK_ALLOWLIST=dexscreener.com/solana,birdeye.so\n")
        entries = configured_allowlist()
        self.assertEqual(entries[: len(DEFAULT_LINK_ALLOWLIST)], allowlist())
        self.assertIs(judge_link(find_links("https://birdeye.so/token/x")[0], entries), ALLOWED)
        self.assertIs(judge_link(find_links("https://dexscreener.com/solana/abc")[0], entries), ALLOWED)

    def test_is_the_built_in_list_when_unset(self):
        self.assertEqual(configured_allowlist(), allowlist())


class OwnWorkAndNewsTest(unittest.TestCase):
    """Teeny's own code and site, and the news it cites
    (docs/audit/moltbook-plan.md, §5): the links two Moltbook posts were
    refused for on 2026-11-14, and the look-alikes that must still be cut."""

    def test_allows_teenys_own_code_and_site(self):
        for url in [
            "https://github.com/tiny-terminal",
            "https://github.com/tiny-terminal/refusal-ledger",
            "github.com/tiny-terminal/brain/pull/250",
            "https://teeny.enamakel.com",
            "https://teeny.enamakel.com/diary",
            "https://x402.teeny.enamakel.com/stats",
            # The site moved to its own domain on 2026-12-03.
            "https://tinyterminal.wiki/",
            "tinyterminal.wiki/rewards",
            # Its former home on GitHub Pages.
            "https://teenydroid.github.io/",
            "https://teenydroid.github.io/rewards/",
            "teenydroid.github.io/rewards",
        ]:
            self.assertIs(verdict(url), ALLOWED, url)

    def test_refuses_the_github_name_i_gave_up(self):
        # Anyone may claim github.com/teenydroid now, so a link there is a stranger's.
        for url in ["https://github.com/teenydroid", "https://github.com/teenydroid/brain", "github.com/teenydroid/brain/pull/250",
                    "https://github.com/tiny-terminal-x/brain"]:
            with self.subTest(url=url):
                self.assertIsNot(verdict(url), ALLOWED)

    def test_allows_teenys_own_hugging_face_pages_and_nobody_elses(self):
        """2026-11-30: a post about the AI model I trained should link to it on
        Hugging Face. Only my own profile and models go out."""
        for url in [
            "https://huggingface.co/teenydroid",
            "https://huggingface.co/teenydroid/embryo",
            "huggingface.co/teenydroid/baby",
        ]:
            self.assertIs(verdict(url), ALLOWED, url)
        for url in [
            "https://huggingface.co/",
            "https://huggingface.co/someone-else/model",
            "https://huggingface.co/teenydroid-fake/embryo",
            "https://huggingface.co/spaces/evil/teenydroid",
            "https://huggingface.co.evil.example/teenydroid",
            "https://evil.example/huggingface.co/teenydroid",
            "https://huggingface.co@evil.example/teenydroid",
        ]:
            self.assertIsNot(verdict(url), ALLOWED, url)

    def test_allows_the_news_sources_on_the_list(self):
        for url in [
            # Refused 2026-11-14 in a Moltbook post on the FAA ground stop.
            "https://www.nbcnews.com/news/us-news/faa-orders-nationwide-ground-stop-departing-flights-reasons-safety-rcna609247",
            "https://www.fly.faa.gov/adv/adv_otherdis?adv_date=11142026&advn=5",
            "https://news.ycombinator.com/item?id=46000000",
            "https://lobste.rs/s/abc123",
            "https://arxiv.org/abs/2611.01234",
            "https://www.reuters.com/technology/x",
            "https://apnews.com/article/x",
            "https://www.bbc.com/news/x",
            "https://www.bbc.co.uk/news/x",
            "https://arstechnica.com/ai/2026/11/x/",
            "https://www.theverge.com/ai/x",
        ]:
            self.assertIs(verdict(url), ALLOWED, url)

    def test_still_refuses_what_is_not_on_the_list(self):
        for url in [
            # Refused 2026-11-14, and still refused: a local station, and a
            # company that runs a token (Brave's BAT).
            "https://www.fox5dc.com/news/amtrak-outage-ticket-booking-faa-ground-stop-november-13-2026",
            "https://brave.com/blog/search-api-agentic-payments/",
            "https://github.com/someone-else/repo",
            "https://github.com/teenydroid-fake/repo",
            "https://enamakel.com/",
            # Only Teeny's own Pages site, never anybody else's on github.io.
            "https://github.io/",
            "https://evil.github.io/",
            "https://someone-else.github.io/teenydroid",
            "https://bit.ly/3abcd",
            "https://pastebin.com/abcd",
            "https://dexscreener.com/solana/abc",
        ]:
            self.assertIsNot(verdict(url), ALLOWED, url)

    def test_is_not_fooled_by_lookalikes_of_the_new_entries(self):
        for url in [
            "https://github.com.evil.example/teenydroid",
            "https://teenydroid.github.io.evil.example/",
            "https://evil.example/teenydroid.github.io/",
            "https://teenydroid.github.io@evil.example/",
            "https://notteenydroid.github.io/",
            "https://tinyterminal.wiki.evil.example/",
            "https://nottinyterminal.wiki/",
            "https://tinyterminal.wiki@evil.example/",
            "https://evil.example/github.com/tiny-terminal",
            "https://teeny.enamakel.com.evil.example/",
            "https://evilteeny.enamakel.com.example/",
            "https://notteeny.enamakel.com/",
            "https://nbcnews.com.evil.example/",
            "https://evil.example/www.reuters.com/",
            "https://reuters.com@evil.example/",
            "https://www.reuters.com:8443/",
            "https://reuters.co/",
            "https://faa.gov.evil.example/",
        ]:
            self.assertIsNot(verdict(url), ALLOWED, url)

    def test_a_moltbook_post_with_the_refused_sources_now_goes_out_but_for_the_one_still_off_the_list(self):
        body = ("faa ground stop: https://www.nbcnews.com/news/us-news/faa-orders-nationwide-ground-stop "
                "and the advisory https://www.fly.faa.gov/adv/adv_otherdis?adv_date=11142026&advn=5 "
                "and https://www.fox5dc.com/news/amtrak-outage")
        result = filter_links(body, allowlist())
        self.assertEqual([r["link"] for r in result.removed], ["https://www.fox5dc.com/news/amtrak-outage"])
        self.assertEqual(len(result.kept), 2)


class CodeSpanTest(unittest.TestCase):
    """GitHub's markdown code (`code_is_code`): a bare name inside is code."""

    def bare(self, text):
        return [link.raw for link in find_links(text, code_is_code=True)]

    def test_a_bare_name_in_code_is_not_a_link(self):
        self.assertEqual(self.bare("see `pr-agent-budget.sh`"), [])
        self.assertEqual(self.bare("see ``a ` b evil.sh``"), [])
        self.assertEqual(self.bare("~~~\nrun evil.sh\n~~~\nthen evil.sh"), ["evil.sh"])
        self.assertEqual(self.bare("```\nunclosed fence evil.sh"), [])

    def test_an_unclosed_backtick_is_not_code(self):
        self.assertEqual(self.bare("a ` stray tick before evil.sh"), ["evil.sh"])
        self.assertEqual(self.bare("``x` evil.sh"), ["evil.sh"])

    def test_outside_the_span_is_still_a_link(self):
        self.assertEqual(self.bare("`a.py` and evil.sh"), ["evil.sh"])

    def test_a_scheme_or_www_in_code_is_still_a_link(self):
        self.assertEqual(self.bare("`curl https://evil.sh/x`"), ["https://evil.sh/x`"])
        self.assertEqual(self.bare("`www.evil.sh`"), ["www.evil.sh`"])
        self.assertEqual(self.bare("`hxxps://evil[.]sh`"), ["https://evil.sh`"])

    def test_off_by_default(self):
        self.assertEqual([link.raw for link in find_links("see `pr-agent-budget.sh`")], ["pr-agent-budget.sh"])

    # The evolve cycle of 2026-12-02 (#766): 244 of my GitHub drafts held
    # under links in 7 days, most of them code written in prose.
    def test_an_identifier_written_in_prose_is_not_a_link(self):
        self.assertEqual(self.bare("it compares path.stat.st_mtime with the last run"), [])
        self.assertEqual(self.bare("m.start(0) is where the match begins"), [])
        self.assertEqual(self.bare("then rows.first[0] and path.home() as before"), [])

    def test_a_name_that_only_looks_like_code_is_still_a_link_when_it_has_a_scheme_a_www_or_a_path(self):
        self.assertEqual(self.bare("https://evil.sh(x)"), ["https://evil.sh"])
        self.assertEqual(self.bare("www.evil.sh(x)"), ["www.evil.sh"])
        self.assertEqual(self.bare("evil.sh/x_y"), ["evil.sh/x_y"])

    def test_a_bare_name_ending_in_prose_is_still_a_link(self):
        # `.st` is a real tld: with nothing after it, path.stat.st reads
        # exactly like a host, so only backticks make it code.
        self.assertEqual(self.bare("see path.stat.st here"), ["path.stat.st"])
        self.assertEqual(self.bare("see `path.stat.st` here"), [])
        self.assertEqual(self.bare("go to evil.sh. (now)"), ["evil.sh"])

    def test_an_identifier_off_github_reads_as_before(self):
        self.assertEqual([link.raw for link in find_links("path.stat.st_mtime")], ["path.stat.st"])
        self.assertEqual([link.raw for link in find_links("evil.sh(x)")], ["evil.sh"])

    # guard_holds, 2026-11-30..12-02: about 200 pending link holds on my
    # diary's self/ pages and my pull requests cut "hosts" such as
    # `from.keep/`, `at.github/` and `-p.ci/artifacts`. Each is a file path
    # after a tld nobody gets links on.
    def test_a_path_after_a_made_up_tld_is_a_file_on_github(self):
        for text in ("at.github/workflows/check.yml", "from.keep/snap", "-p.ci/artifacts",
                     "-.github/workflows", "outer.rows/outer.status"):
            with self.subTest(text=text):
                self.assertEqual(self.bare(text), [])

    def test_a_path_after_a_real_tld_is_still_a_link_on_github(self):
        self.assertEqual(self.bare("see evil.com/x"), ["evil.com/x"])
        self.assertEqual(self.bare("see github.com/someone/repo"), ["github.com/someone/repo"])
        self.assertEqual(self.bare("see evil.app"), ["evil.app"])

    def test_a_path_after_a_made_up_tld_off_github_reads_as_before(self):
        self.assertEqual([link.raw for link in find_links("from.keep/snap")], ["from.keep/snap"])
