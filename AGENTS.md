# Project maintenance

Canonical repository: https://github.com/Keraster/agv-dxf-generator

After each completed stage, commit and push changes as requested by the owner. Never commit credentials, user maps, tag registries, or user export batches. Preserve tag numbering, the full TAG caption with eight digits, and grouped output folders.

Current default geometry: 87 × 87 mm, R6, black base 0.9 mm, white pattern 0.3 mm, total 1.2 mm. Validate geometry changes with the existing print and STEP round-trip tests.

Optional fill_voids adds BLACK_FILL in the white layer cutouts at the same height as WHITE_PATTERN; it must not increase total thickness. Test this path with test_fill as well as the two-part regression tests.

Product 2.0 uses SettingsStore in %APPDATA%/AGV-Metki; never migrate or reset user accounting silently. Test lifecycle changes with test_product. Installer AppId and default installation directory must remain stable across releases. Do not put user results in the installer payload.
