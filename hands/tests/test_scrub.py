"""scrub: one line safe to keep and publish, addresses included."""

from __future__ import annotations

import unittest

from teeny_hands.scrub import scrub


class ScrubTest(unittest.TestCase):
    def test_an_email_address_is_taken_out(self):
        self.assertEqual(scrub("mail me at jane.doe@example.com please"),
                         "mail me at [address] please")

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

    def test_a_url_without_its_scheme_is_taken_out(self):
        self.assertEqual(scrub("reset at example.com/reset?sig=short now"),
                         "reset at [url] now")
        self.assertEqual(scrub("see www.example.com/private here"),
                         "see [url] here")
        self.assertEqual(scrub("login user:pass@example.com/admin here"),
                         "login [url] here")
        self.assertEqual(scrub("local localhost:8080/admin?sig=short here"),
                         "local [url] here")
        # A dotted name with no path is prose, not a URL.
        self.assertEqual(scrub("module os.path.join called"),
                         "module os.path.join called")

    def test_dotted_numbers_and_file_anchors_are_not_urls(self):
        self.assertEqual(scrub("rated 4.5/5 today"), "rated 4.5/5 today")
        self.assertEqual(scrub("python 3.12/3.13 both"), "python 3.12/3.13 both")
        self.assertEqual(scrub("see README.md#tests for it"),
                         "see README.md#tests for it")
        self.assertEqual(scrub("net 10.0.0.1/24 here"), "net [host]/24 here")

    def test_an_email_and_a_lone_host_port_are_not_urls(self):
        self.assertEqual(scrub("mail to ada@example.com please"),
                         "mail to [address] please")
        self.assertEqual(scrub("local localhost:18787 here"),
                         "local localhost:18787 here")
        self.assertEqual(scrub("login user:pass@example.com:8080 here"),
                         "login [url] here")
        self.assertEqual(scrub("did you check README.md?"),
                         "did you check README.md?")
        self.assertEqual(scrub("lib/node_modules/socket.io/dist"),
                         "lib/node_modules/socket.io/dist")
        self.assertEqual(scrub("see //cdn.example.com/x here"),
                         "see [url] here")
        self.assertEqual(scrub("login user:pass@10.0.0.1/x here"),
                         "login [url] here")
        self.assertEqual(scrub("reset 10.0.0.1:8080/reset?sig=secret now"),
                         "reset [url] now")
        self.assertEqual(scrub("reset 10.0.0.1/reset?sig=secret now"),
                         "reset [url] now")

        self.assertEqual(scrub("login //10.0.0.1/reset?sig=short here"), "login [url] here")
        self.assertEqual(scrub("login //10.0.0.1:8080/reset?sig=short here"), "login [url] here")

    def test_a_www_prefix_that_is_userinfo_is_not_a_host(self):
        # www.sales is the userinfo here, not a host: taking it as one left
        # "@example.com/reset?sig=short" standing.
        self.assertEqual(scrub("reset www.sales@example.com/reset?sig=short now"),
                         "reset [url] now")
        self.assertEqual(scrub("mail www.sales@example.com please"),
                         "mail [address] please")
        self.assertEqual(scrub("see www.example.com here"), "see [url] here")

    def test_a_repeated_dotted_quad_token_is_one_url(self):
        # Searching the rest of the token for a ? or # at every dotted quad
        # rescanned the suffix each time; a path that is not a CIDR suffix
        # is a URL, so the first quad takes the whole token.
        self.assertEqual(scrub("1.1.1.1/:" * 200), "[url]")
        self.assertEqual(scrub("net 10.0.0.1/24 here"), "net [host]/24 here")
        self.assertEqual(scrub("reset 10.0.0.1/123.json?sig=short now"),
                         "reset [url] now")
        self.assertEqual(scrub("reset 10.0.0.1/reset?sig=secret now"),
                         "reset [url] now")

    def test_an_ipv6_quad_url_goes_whole(self):
        # The dotted-quad pass alone left the IPv6 prefix standing.
        self.assertEqual(
            scrub("reset 2001:db8:1234:5678:9abc:def0:192.0.2.1/reset?sig=short now"),
            "reset [url] now")
        self.assertEqual(
            scrub("reset [2001:db8:1234:5678:9abc:def0:192.0.2.1]/reset?sig=short now"),
            "reset [url] now")
        self.assertEqual(scrub("host 2001:db8:1234:5678:9abc:def0:192.0.2.1 here"),
                         "host [host] here")

    def test_clock_times_and_scope_separators_survive(self):
        self.assertEqual(scrub("meet at 12:34:56 today"),
                         "meet at 12:34:56 today")
        self.assertEqual(scrub("use std::vector v"), "use std::vector v")

if __name__ == "__main__":
    unittest.main()
