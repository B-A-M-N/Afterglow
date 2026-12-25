# Afterglow 0.6  ·  Movie night in your world

Both panels use the cinema already in your scene. The PC running SteamVR needs no companion window or video server. You can install either panel or both. The regular **Sources** menu and SDK URL field work independently.

**Test before gifting.** These are experimental connections. A standard desktop search received HTTP 403. Unity and VRChat client behavior remain unverified. See [Testing](../TESTING.md) for the offline lab and local scene generator. In particular, I could not confirm that VRMovie accepts requests from other worlds. Keep a working copy of the scene with the regular player.

## Add the panels

1. Follow the [Unity guide](README.md) through **Tools → Afterglow → 4**. If upgrading a 0.2 scene, import the updated package, keep the existing program asset and cinema, compile all UdonSharp programs and run **4** on that cinema. Work in a copy of the scene.
2. Select **Afterglow - shared cinema** in the Hierarchy. Choose **Tools → Afterglow → 5 - Add experimental VRMovie panel**. This adds **Movies** above **Sources**.
3. For the independent browser, add [ArtificialVR's VPM repository](https://artifishvr.github.io/MediaUI/) to Creator Companion. Install [MediaUI 0.8.0](https://github.com/artifishvr/MediaUI/releases/tag/0.8.0) in the same Worlds project (SDK 3.9.0 or newer). Wait for compilation. Select the cinema again and run **6 - Add optional MediaUI browser**. This places a separate panel to the left. The installer creates the prefab instance for you.
4. Check placement and controller reach. Save, reopen, select the cinema root and run **7 - Verify movie panel wiring**. The check examines scene references and address tables offline. Run **Build & Test** for Windows. Test in a private instance before sharing.

## VRMovie

Open **Movies**. Leave the prefilled address in place and add the title after `q=`. If the keyboard replaces the entire field, enter a complete search such as `https://vr-m.net/0/s?q=Big+Buck+Bunny`. Use **Reset** to restore the prefix. Availability of any particular title is unknown.

1. Choose **Search**. The service receives the search. Other viewers keep watching the current video. **Prev** and **Next** page through up to 50 returned positions, five per page. Unreadable entries are skipped. The service can return fewer.
2. Choose a row. Wait at least six seconds from the search, then press **Check title**. Only this result is requested. The integration assumes the provider associates the selection with the most recent search. Avoid simultaneous searches from the same connection.
3. Read the confirmation. Choose **Play for room** within 45 seconds to send the link to the SDK player. Closing the panel cancels the local selection. Search results expire after two minutes. Read the status above the screen for local ready, start and error events. A submission by itself cannot confirm playback.

The [community reference](https://github.com/ItsAlphaNeon/OpenVRMInterface/tree/4f0e84edc068280ba49b3b0ba22cad721b47be4b) uses a server. Afterglow instead asks the service directly using VRChat string loading. It assumes a JSON results list and a selection by original position. It checks the returned title, year when both supply one, and an integer playback ID from 0 to 9999. A response containing only an ID will fail the title check. The editor prepares 50 selection URLs and 10,000 possible playback addresses because [Udon restricts URL creation](https://creators.vrchat.com/worlds/udon/external-urls/). These take space in the scene. They cause no bulk downloads.

If a request times out, try another title. Afterglow ignores overdue replies and holds the exact outstanding address until its reply arrives. If several calls never return, use Sources or rejoin. A 403, a login page or incompatible response can mean the service requires its own integration. Afterglow has no special access. Use the other panel or **Sources** if this happens.

## MediaUI and Nya Media

Enter `https://nya.llc` in MediaUI's provider prompt if asked. Use its own movie, TV or anime controls. Its play action submits a link to the room immediately through Afterglow. Its results and pagination belong to MediaUI. It does not use VRMovie.

**Search contract (checked 2026-12-20).** MediaUI 0.8.0 builds its search URLs as `https://vrc.nya.llc/v1/mov/search?input=                        Movie Search →   ` (and the TV/anime equivalents). Two problems: the live Nya API expects `?q=`, and the decorative "Movie Search →" text sits **inside the query value**, so typing after it searches for "Movie Search → sting". `?input=` returns `{"message":"Internal Error"}`; `?q=Big+Buck+Bunny` returns results with `title`, `releaseYear` and a numeric `vrcurl`. The top lists (`/v1/mov/top`, `/v1/tv/top`, `/v1/anime/top`) use separate endpoints and work either way, so the panel can browse without search.

Those search URLs are private, non-serialized fields, so a scene cannot patch them. Apply the fix once after installing MediaUI:

```bash
python Tools/patch-mediaui.py /path/to/YourWorldsProject
```

The tool verifies the package is 0.8.0 and the source matches the known upstream SHA-256, replaces the three initializers with clean `.../v1/<cat>/search?q=` values, and replaces the request lifecycle in two stages. Stage 1 admits a request before any UI mutation, ignores a repeated click on the loading category, supersedes a different category, applies the same ownership check to success and error, enforces a 150 s deadline, guards a same-URL retry for 30 s, requires an object JSON root, validates `vrcurl` as a non-negative integer in range, skips malformed playable rows while keeping details-only entries, and logs the response by length only. Stage 2 tracks up to 12 outstanding URLs independently: revisiting a category adopts its pending download instead of issuing a third request, a cooldown rejection changes nothing, the search field is restricted to the selected Nya prefix and a title (rejecting whitespace, other hosts, other categories, `?input=`, `&` and `#`), a string ID is not treated as a details-only row, and an empty playback URL is never bound.

The tool validates the result against the search contract **and** both stages' runtime repairs, writes atomically, keeps a pristine rollback copy, verifies that copy's digest before restoring, and writes `.afterglow-mediaui-patch.json`. It installs from pristine 0.8.0 and migrates deterministically from the earlier patch or the stage-1 candidate via that backup.

Reimport the project, then run step 6 again. Step 7 reports `Search URLs use ?q=` only when the complete patch is present; it rejects missing, duplicate, malformed, mixed and unexpected definitions and a source with clean search strings but no runtime repairs. Use `--check` to validate without writing and `--rollback` to restore the original byte-for-byte. The patch is local to your project; the upstream package is not redistributed or modified in the release.

The runtime behaviour is covered by `Tests/mediaui-regression` (38 scenarios: category switching, duplicate clicks, unrelated success/error, timeout recovery, late replies, same-URL retry, Movies → TV → Movies races, cooldown rejection, request-table saturation, fractional/negative/out-of-range IDs, empty and missing pools, non-object JSON, mixed valid/invalid rows, details-only entries, blank and non-provider searches, missing UI references) and by the 25 editor checks. Both run against the exact patched file.

**If automatic setup fails**, check [MediaUI's installation guide](https://mediaui.vrc.bz/get-started/). For manual setup, create an empty child called **Afterglow MediaUI** under **Local stage** and put one MediaUI prefab inside. On its **NyaResultsManager**, set **Video Player UI Controller** to the cinema root's UdonBehaviour and **Url Input Field** to the same SDK input assigned to **Media Input** on AfterglowView. Keep MediaUI's own search input intact. Enable **Accept Media UI** on AfterglowView and run step 7 again. The feedback label is optional in manual setup. This is a custom adapter.

MediaUI © ArtificialVR is installed separately under [CC BY-NC-SA 4.0](https://mediaui.vrc.bz/license/). Retain its credits, respect the noncommercial terms and share adaptations under the same license. Neither the provider nor its content is included in Afterglow.

## Two-viewer check

- Start a known working link from **Sources**. Verify sound and picture for both viewers. Then try each installed panel separately with media you have permission to share.
- Each viewer decides whether to enable **Allow Untrusted URLs** for external providers. Review [string loading](https://creators.vrchat.com/worlds/udon/string-loading/) and [video domain rules](https://creators.vrchat.com/worlds/udon/video-players/www-whitelist/). Hosts can see client requests. Do not enter passwords or private links.
- Check that browsing, paging and cancelling leave the room's video alone. Confirm both viewers get the chosen title after playback starts, then test a late join. A link may expire or be restricted to one client. Check that a failed search leaves direct playback usable.
- If only MediaUI's adapter fails, the publisher also documents a standalone setup with VizVid. Test that in a separate scene to avoid competing players.
