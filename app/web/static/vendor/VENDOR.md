# Vendored files

Third-party files served from `/static/vendor/`. They are stored byte for byte
as published (`.gitattributes` turns off line-ending conversion here), and
`tests/unit/test_vendor.py` checks each file against the SHA-256 below.

## htmx.min.js

- Package: htmx.org
- Version: 2.0.11
- Source: https://registry.npmjs.org/htmx.org/-/htmx.org-2.0.11.tgz (file `package/dist/htmx.min.js`)
- Tarball integrity (from the registry metadata): sha512-Thx/WtpeOQqSrqBCw/A1cwGJGg4UrVa3+sW0GmrM3p4gJgO89ecH4qtbnyzDDWFvBTqjnIMCgELTNt636dtamA==
- SHA-256 of htmx.min.js: d6fdc75f204e6bdefa99b69bf1e6d4ac69b8a364f77929f45c13476b4000f717
- License: 0BSD (Zero-Clause BSD)

To update: download the tarball of the new version, check it against
`dist.integrity` from `https://registry.npmjs.org/htmx.org`, take only
`package/dist/htmx.min.js`, and update the version, URL and both hashes here.
