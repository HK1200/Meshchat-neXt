# Local changes

Upstream: RFnexus/micron-parser-js at
`ce24ce44adf804230a16520a9f79cd5f183c0bb5`. The upstream license is unchanged.

Heading-anchor generation now joins complete ASCII alphanumeric words instead
of trimming a punctuation-replacement result with suffix regular expressions.
This preserves existing anchors and avoids the trim expression reported by
CodeQL for repeated hyphens. The old normalization already collapsed adjacent
punctuation, so the alert alone did not establish an exploitable slowdown in
the complete pipeline. Compatibility and large-input checks cover the changed
path. `UPSTREAM.json` retains both upstream and local parser digests.
