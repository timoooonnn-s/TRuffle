"""The README is the manual - it is linked from the help page and shipped in the bundle,
so a link in it that goes nowhere is a real defect.  This found one that had been broken
for a while (`#your-own-devices`, for a section called "Devices that are not in the list")
and two sections documenting features that had been removed."""

import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def slug(heading):
    """GitHub's anchor for a heading: lower case, punctuation dropped, spaces to dashes."""
    text = re.sub(r"[`*_\[\]()]", "", heading.strip().lower())
    return re.sub(r"\s+", "-", re.sub(r"[^\w\s-]", "", text)).strip("-")


class TestReadme(unittest.TestCase):

    def setUp(self):
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as f:
            self.text = f.read()
        self.headings = {slug(m.group(2)) for m in re.finditer(r"^(#{1,6})\s+(.*)$", self.text, re.M)}

    def test_every_internal_link_points_at_a_heading(self):
        links = set(re.findall(r"\]\(#([^)]+)\)", self.text))
        self.assertTrue(links)
        self.assertEqual(sorted(links - self.headings), [])

    def test_the_contents_list_and_the_sections_agree(self):
        """A section added without a contents entry is invisible; an entry whose section is
        gone is a dead link in the first thing anyone reads."""
        contents = re.findall(r"^- \[.*?\]\(#([^)]+)\)$", self.text, re.M)
        sections = [slug(m.group(1)) for m in re.finditer(r"^## (.*)$", self.text, re.M)]
        self.assertEqual([c for c in contents if c not in sections], [], "contents entry without a section")
        self.assertEqual([s for s in sections if s not in contents], [], "section missing from the contents")

    def test_no_link_to_a_file_that_is_not_there(self):
        for target in set(re.findall(r"\]\((?!https?:|#)([^)#]+)", self.text)):
            self.assertTrue(os.path.exists(os.path.join(ROOT, target)), "README links to %s" % target)
