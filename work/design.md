# Turkey Photobook Curation — Short Design

**Intent:** Pick the best photo from each scene in ~1,942 Turkey trip photos (394 ARW Sony + 1,543 HEIC iPhone + 5 JPG; 43 `.aae` sidecars excluded) for a photobook.

**Goals:** scene-based stacks, algorithm finds them; user picks with agent's suggestion; output = original photo as JPG.

**Constraints:** work folder only (`work/`), never write to the source folder; no retouching; basic and fast.

**How (one file, `work/curate.py`):** thumbnails via `sips` → features (dHash + HSV histogram) → agglomerative clustering (average linkage, distance threshold) → per-stack ranking (sharpness/exposure/saturation) → static `review.html` (relative thumbnails, click to pick, copies picks JSON) → export `work/output/<num>-<stack>.jpg` + `work/not-chosen/` copies.

**Rejected:** CLIP embeddings (torch + ~1GB, overkill); fixed-k-means (arbitrary stack count).
