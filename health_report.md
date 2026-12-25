# Deep Stream Auto-Audit Report
- **Last Sync:** 2026-12-25 12:47 UTC
- **Active Clean Mirrored Plugins:** 35 / 35
- **Smali Fortress Revision:** v5 (Smali 3.0.10 | Rules v4)
- **Sync Breakdown:** Updated `5` | Hotfixes `1` | Neutralized `12` sinks across `6` plugins | Anti-Downgrade `3` | Quarantined `0` | Cached `22` | Fallbacks `4`

## Active Extensions
- `4khdHub` (v4, `hi`, 94 KB)
- `AnimeDubHindi` (v5, `hi`, 65 KB)
- `Anizone` (v4, `en`, 60 KB)
- `Bollyflix` (v33, `hi`, 37 KB)
- `CastleTvProvider` (v48, `ta`, 84 KB)
- `CineStream` (v487, `en`, 678 KB)
- `CNC Verse` (v117, `ta`, 91 KB)
- `DocumentaryArea` (v2, `en`, 15 KB)
- `Eclipsia` (v25, `en`, 1102 KB)
- `EclipsiaAnime` (v16, `en`, 1028 KB)
- `EliteStreams` (v12, `hi`, 60 KB)
- `Hdhub4u` (v4, `hi`, 87 KB)
- `HiAnime` (v5, `en`, 210 KB)
- `IndStream` (v151, `hi`, 544 KB)
- `JioTV` (v52, `hi`, 104 KB)
- `JioTVPlusProvider` (v2, `ta`, 58 KB)
- `JustPlay` (v65, `en`, 712 KB)
- `KmMovies` (v6, `hi`, 94 KB)
- `MovieBox (A)` (v59, `ta`, 89 KB)
- `MovieBox (B)` (v14, `hi`, 113 KB)
- `MovieBox (C)` (v53, `hi`, 362 KB)
- `MoviesDrive` (v33, `hi`, 46 KB)
- `MoviesHunt` (v4, `hi`, 70 KB)
- `Moviesmod` (v33, `hi`, 43 KB)
- `Multimovies` (v52, `hi`, 132 KB)
- `NetMirror` (v12, `en`, 769 KB)
- `OnShort` (v4, `en`, 17 KB)
- `StreamHubOne` (v109, `hi`, 1757 KB)
- `StreamPlay` (v776, `en`, 2464 KB)
- `SuperStream` (v62, `en`, 341 KB)
- `UHDmoviesProvider` (v56, `en`, 271 KB)
- `VegaMovies (A)` (v21, `hi`, 96 KB)
- `VegaMovies (B)` (v90, `hi`, 290 KB)
- `VegaMovies (C)` (v11, `en`, 89 KB)
- `WatchDrama` (v1, `en`, 58 KB)

## Neutralization, Hotfix & Anti-Downgrade Events
- `Eclipsia`: blocked upstream downgrade (upstream v22 < cached v25); kept v25
- `EclipsiaAnime`: blocked upstream downgrade (upstream v15 < cached v16); kept v16
- `HiAnime` (v5): neutralized 2 sink(s) [buymeacoffee, goal missed, keep it alive, monthly goal]
- `HiAnime` (v5): silent same-version hotfix synced
- `JustPlay` (v65): neutralized 2 sink(s) [buymeacoffee, discord.gg/, join discord, monthly goal]
- `MovieBox (C)` (v53): neutralized 2 sink(s) [buymeacoffee, goal missed, keep it alive, monthly goal]
- `NetMirror`: blocked upstream downgrade (upstream v11 < cached v12); kept v12
- `StreamPlay` (v776): neutralized 2 sink(s) [buymeacoffee, goal missed, keep it alive, monthly goal]
- `SuperStream` (v62): neutralized 2 sink(s) [buymeacoffee, goal missed, keep it alive, monthly goal]
- `UHDmoviesProvider` (v56): neutralized 2 sink(s) [buymeacoffee, goal missed, keep it alive, monthly goal]

## Plugin Fallbacks & Warnings
- `AnimeDubHindi`: preserved cache (HTTP Error 503: Backend.max_conn reached)
- `EliteStreams`: preserved cache (HTTP Error 503: Backend.max_conn reached)
- `Multimovies`: preserved cache (missing in upstream repo 'indflix')
- `VegaMovies (B)`: preserved cache (HTTP Error 503: Backend.max_conn reached)
