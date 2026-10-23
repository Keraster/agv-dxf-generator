# Project maintenance

Canonical repository: https://github.com/Keraster/agv-dxf-generator

After each completed stage, commit and push changes as requested by the owner. Never commit credentials, user maps, tag registries, or user export batches. Preserve tag numbering, the full TAG caption with eight digits, and grouped output folders.

Current default geometry: 87 × 87 mm, R6, black base 0.9 mm, white pattern 0.3 mm, total 1.2 mm. Validate geometry changes with the existing print and STEP round-trip tests.

Optional fill_voids integrates cutout filling into BLACK_BASE as a single connected solid and watertight mesh, without internal contact faces. No separate BLACK_FILL component/file/layer is exported; total thickness is unchanged. Test this path with test_fill as well as the two-part regression tests.

Product 2.0 uses SettingsStore in %APPDATA%/AGV-Metki; never migrate or reset user accounting silently. Test lifecycle changes with test_product. Installer AppId and default installation directory must remain stable across releases. Do not put user results in the installer payload.

Product 2.1 adds optional plate_layout (bed_width/depth/margin/gap) and independent face_down. Preserve default-off plate mode and individual files. Validate both switches, layout bounds and underside barcode decoding with test_plates/test_orientation. Reset only label geometry and orientation, never numbering or printer area.

Container mode uses an independent Метки_тары registry namespace, ignores maps, forces face down and has a 100 mm footprint. MOUNT is a separate component/material: editable plate thickness (default 10 mm), ribs 4 mm, editable inner gap and rib height. Validate with test_container, including format selection and UI profile persistence.

Container-only without_base replaces BLACK_BASE with BLACK_PATTERN at the same thickness as WHITE_PATTERN. Both contact MOUNT directly; ordinary labels retain their base. Test thickness, labels/axes coverage and persistence with test_mount_options.

Typography settings: tag_stroke/xy_stroke change full stroke width in mm, axis_width is full line width. Positive X/Y arrowheads are filled; negative arrowheads keep outlines. Verify readability, fill topology and round-trip with test_typography.

3MF includes a Bambu H2D Pro 0.4 / Generic PLA project profile, explicit part materials and 100% pattern infill. Individual build items are centered at (150,160); plate placements stay unchanged. Keep the stock-derived profile free of user/device credentials. Run test_print_profile, including native Bambu CLI slicing when available, after profile or 3MF metadata changes. Do not claim physical print validation from toolpath tests.

3MF quality ranges preserve 0.1 mm face-up detail. Since 2.10.1, face-down uses the balanced profile: first layer normally 0.14 mm (adjusted for thin patterns), then colour layers up to 0.28 mm, exactly matching the selected colour thickness without a residual layer below 0.08 mm. Bulk uses 0.28 mm. Verify range bounds, thin first-layer axes and actual sliced layer heights.

2.10.1 speeds: face-down first layer 30/50 and colour walls 80/160; face-up first layer 20/30 and colour walls 40/80. MOUNT keeps standard H2D Pro speeds 200/300/350/250 with the unchanged 12 mm3/s PLA cap. Verify all 16 codes from first-layer toolpaths. Do not change acceleration, temperature, cooling or structural settings as part of speed tuning without checking their implications. The user confirmed physical quality of the balanced profile; the enlarged, spaced TAG caption needs a new physical print. Preserve eight digits, glyph counters, white channels and code quiet zones in test_typography.

2.10.2 overrides face-down settings from the third physical model layer using non-overlapping height ranges. Preserve the first two layer planes, speeds and geometry. Backing uses outer/inner widths 0.50/0.60 mm, infill 0.60 mm, wall speeds 200/300 and solid/sparse infill 250/350. For the bulk range containing MOUNT, keep original wall widths and widen only infill; wider rib walls were slower in native slicing. Preserve three walls, shell thickness, fill density, 12 mm3/s flow cap, temperature, acceleration and cooling. Face-up remains unchanged. Verify test_fast_backing, test_print_profile and native multi-plate slicing; toolpath checks do not establish physical strength or print quality.

Use deterministic H2D Pro Manual filament mapping 1/2/1 (black/white/mount) in project and plate metadata; ensure first-layer barcodes decode after nozzle assignment changes.

Manual 1/2/1 applies only when the built geometry lies inside shared nozzle X=25..325; edge plates retain Auto For Flush so their positions need not move. Check native slicing for these plate exports.

2.8.3 enables reduce_crossing_wall with a 50% detour limit and disables reduce_infill_retraction_mode. Preserve stock retraction lengths/speeds, thermal settings and structural settings. Check that Bambu retains these options after slicing and that all 16 first-layer codes decode. Do not promise that software alone removes physical nozzle contamination or moisture defects.

2.9.0 fresh UI uses H2D_PRESET: working rectangle 300x320, origin X=25, 50 mm front reserve, 2 mm margins/gaps. Generic LabelSettings keeps legacy defaults for existing files/CLI. Editor/manifest positions are local; all plate formats add bed_origin_x exactly once. Explicit tower coordinates are physical printer coordinates; Bambu computes final tower depth. Validate nine-label native slicing with test_workspace. Preserve saved settings until the preset button is used, and keep the plate export switch independent.

2.9.1 editor tower selection uses index -1; do not mix it into label group operations. Undo snapshots include immutable settings. Tower position is shared across plates and saved only on dialog acceptance. Validate tower_depth envelope plus 3 mm brim and bed_gap against every plate. This is not a substitute for slicing the actual computed tower. Run test_tower_editor and native test_workspace for these changes.

2.9.2 plates_only is effective only with plate_layout; default false preserves individual exports. Effective formats omit DXF in this mode. Keep every TAG in the manifest and registry. tag_files also recovers reservations from existing PLATE files and their manifest placements; released_files ignores each historical plate path per TAG so defective tags can be reissued. Test with test_plates_only and test_reprint. No individual TAG files or empty DXF folder should be created in this mode.

2.9.3 tower placement must survive Bambu GUI 15 mm clamp in shared X=25..325, Y=0..320. Preset X42/Y15/width60/depth33; explicit tower uses prime_tower_rib_wall=0 so width is honored. Reject incompatible coordinates, never fake a 3MF lock. Upgrade only exact legacy stock tower without custom layouts. Keep purge volumes and label/structure geometry unchanged. Test workspace, tower editor and print profile.

2.10.0 batch_project adds 3MF/BATCH.3mf only when plate_layout and 3MF are active; retain individual PLATE files. Use unique resource IDs, 1-based ordinal layer-range IDs, per-plate tower arrays, and Bambu H2D physical bed grid strides 420/-384. Limit 36 plates before writing; account for BATCH in manifest recovery and defective-tag release. Test test_batch_project with native all-plate slicing and test_product persistence. No automatic printer dispatch.
