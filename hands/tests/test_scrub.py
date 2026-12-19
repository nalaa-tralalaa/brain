"""scrub: one line safe to keep and publish, addresses included."""

from __future__ import annotations

import unittest

from teeny_hands.scrub import scrub


class ScrubTest(unittest.TestCase):
    def test_an_email_address_is_taken_out(self):
        self.assertEqual(scrub("mail me at jane.doe@example.com please"),
                         "mail me at [address] please")

    def test_a_single_label_or_ip_domain_email_is_taken_out(self):
        for text in ("bob@localhost", "bob@[127.0.0.1]", "bob@[::1]",
                     "bob@10.0.0.5", "bob@::1"):
            self.assertEqual(scrub("mail " + text + " please"),
                             "mail [address] please", text)
        self.assertEqual(scrub("install react@v18 or pkg@next now"),
                         "install react@v18 or pkg@next now")

    def test_an_ip_domain_email_with_more_after_the_address_goes_whole(self):
        # A hostname starting with four numeric labels and an
        # IPv4-mapped domain were cut short, leaving ".nip.io" and
        # ".0.2.1" behind: the whole domain is the address.
        for text in ("bob@10.0.0.5.nip.io", "bob@::ffff:192.0.2.1"):
            self.assertEqual(scrub("mail " + text + " please"),
                             "mail [address] please", text)

    def test_a_www_link_after_prose_punctuation_is_taken_out(self):
        # A dot in the www. lookbehind hid a link behind an ellipsis:
        # prose punctuation must not hide it, and trailing prose
        # punctuation stays. An email holding a www. is still taken
        # out whole as an address, local part included.
        self.assertEqual(scrub("see ...www.example.com/a?b=1 ok"),
                         "see ...[url] ok")
        self.assertEqual(scrub("see (www.example.com) ok"),
                         "see ([url]) ok")
        self.assertEqual(scrub("see:www.example.com/a ok"),
                         "see:[url] ok")
        self.assertEqual(scrub("see www.example.com/@chef ok"),
                         "see [url] ok")
        for text in ("bob@www.example.com", "bobwww.example@host.net",
                     "bob.www.example@host.net", "www.bob@example.com"):
            self.assertEqual(scrub("mail " + text + " please"),
                             "mail [address] please", text)

    def test_a_dotted_domain_starting_with_an_ipv4_prefix_goes_whole(self):
        # The IPv4 prefix matched first and left "..example.com"
        # behind: the dotted domain is tried before the prefix, so
        # the whole domain is the address.
        for text in ("bob@10.0.0.5..example.com",
                     "bob@10.0.0.5.example.com", "bob@10.0.0.5"):
            self.assertEqual(scrub("mail " + text + " please"),
                             "mail [address] please", text)

    def test_a_clock_time_after_an_at_sign_stays(self):
        # A clock time is not an IPv6 domain: meet@12:34:56 must not
        # be read as an address.
        for text in ("meet@12:34:56", "meet@12:34", "meet@1:02:03"):
            self.assertEqual(scrub(text), text, text)

    def test_a_compressed_ipv6_email_is_taken_out(self):
        # A compressed IPv6 domain holds "::": bob@2001::1 left its
        # local part standing and bob@:: went unnoticed.
        for text in ("bob@2001::1", "bob@::", "bob@2001::",
                     "bob@2001:db8::192.0.2.1"):
            self.assertEqual(scrub("mail " + text + " please"),
                             "mail [address] please", text)
        # A sentence-ending period stays: dots count only
        # inside an embedded quad.
        self.assertEqual(scrub("mail bob@2001:db8::1."),
                         "mail [address].")

    def test_package_tags_times_and_digests_stay(self):
        # The single-label exclusion is case-insensitive and covers
        # the other channel tags, prerelease versions, clock times
        # and digests, so none of these is read as an address.
        for text in ("install pkg@alpha now", "install pkg@dev now",
                     "install pkg@Latest now", "install react@18-beta now",
                     "meet@5pm", "run nginx@sha256:abcd now"):
            self.assertEqual(scrub(text), text, text)

    def test_an_ipv6_address_is_taken_out(self):
        self.assertEqual(scrub("my server is 2001:db8:85a3::8a2e:370:7334 ok"),
                         "my server is [host] ok")
        self.assertEqual(scrub("loopback ::1 here"), "loopback [host] here")

    def test_an_ipv6_address_ending_in_a_dotted_quad_goes_whole(self):
        # Left to the plain IPv6 pattern, "::ffff:192" went and ".0.2.1"
        # stayed: part of the address leaked.
        self.assertEqual(scrub("host ::ffff:192.0.2.1 here"), "host [host] here")
        self.assertEqual(scrub("host 2001:db8::192.0.2.1 here"), "host [host] here")
        self.assertEqual(scrub("host 2001:db8:0:0:0:0:192.0.2.1 down"), "host [host] down")
        self.assertEqual(scrub("[::ffff:10.0.0.1]:80"), "[[host]]:80")
        self.assertEqual(scrub("plain 192.0.2.1:8080 stays one host"), "plain [host] stays one host")

    def test_clock_times_and_scope_separators_survive(self):
        self.assertEqual(scrub("meet at 12:34:56 today"),
                         "meet at 12:34:56 today")
        self.assertEqual(scrub("use std::vector v"), "use std::vector v")


if __name__ == "__main__":
    unittest.main()
