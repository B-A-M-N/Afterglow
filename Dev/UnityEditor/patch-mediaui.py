#!/usr/bin/env python3
"""Version-specific patch for MediaUI 0.8.0's NyaResultsManager.

Two deterministic stages, both verified against the exact upstream file:

STAGE 1 — search contract and the first request lifecycle.
  The live Nya API expects `?q=` with an empty initial value, and the decorative
  "Movie Search ->" text sits inside the query value. Stage 1 sets the three
  initializers to clean `.../v1/<cat>/search?q=` values and replaces the
  request lifecycle with an admitted, owned, bounded one.

STAGE 2 — detached-request tracking and strict input/result validation.
  Stage 1 still remembered only the currently selected URL, so Movies -> TV ->
  Movies could let an earlier reply settle the newer request, and a cooldown
  rejection could abandon a legitimate request. Stage 2 tracks up to 12
  outstanding URLs independently, reuses a pending download when a category is
  revisited, rejects work only before any UI mutation, restricts the search
  field to the selected Nya prefix and a title, and distinguishes absent IDs
  from malformed ones.

States the tool understands:

    pristine          the exact 0.8.0 file (SHA-256 checked)
    earlier-patched   the first Afterglow patch (SHA-256 checked)
    candidate         the ts3ke46n stage-1 patch (SHA-256 checked)
    patched           this patch's output (validated, not hash-compared)
    unknown           anything else; refused

`--check` validates the complete intended patch, including both stages'
runtime repairs. Three clean search declarations alone are not sufficient.

Usage:
    python Tools/patch-mediaui.py [PROJECT_DIR] [--check] [--rollback] [--force]

PROJECT_DIR defaults to the current directory. The package must already be
installed at Packages/gay.arti.mediaui.
"""

import argparse
import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

EXPECTED_VERSION = "0.8.0"
EXPECTED_ZIP_SHA256 = "8f09dd6b0ef1505a302644ee0d1b291ca011d3f3692b36bba1467302223f0d29"
PRISTINE_SHA256 = "52ca8b0afe3cf62d77b7a9601fb4718539a60e5b3b0bad84d3d52326159e7695"
EARLIER_PATCHED_SHA256 = "86a42cb4bbd221ef0fed98fd449204867205e7ea264237710e6080eecc8fb948"
CANDIDATE_SHA256 = "81430488482a26e10a61add38cbf5e66931c117573db6f74aad41c675703acff"
SOURCE = Path("Packages/gay.arti.mediaui/Runtime/Scripts/NyaResultsManager.cs")
BACKUP = Path("Packages/gay.arti.mediaui/Runtime/Scripts/NyaResultsManager.cs.afterglow-orig")
MANIFEST = Path("Packages/gay.arti.mediaui/.afterglow-mediaui-patch.json")

SEARCH_RE = re.compile(
    r'private\s+VRCUrl\s+(searchURL_(movies|tv|anime))\s*=\s*'
    r'new\s+VRCUrl\("https://vrc\.nya\.llc/v1/(mov|tv|anime)/search\?q="\);'
)
EXPECTED = {"searchURL_movies": "mov", "searchURL_tv": "tv", "searchURL_anime": "anime"}

# Every one of these must be present in the patched source: the search
# contract plus both stages' runtime repairs.
REQUIRED = [
    "private const int Capacity = 12;",
    "private string[] keys = new string[Capacity];",
    "private float[] deadlines = new float[Capacity];",
    "private bool[] cooling = new bool[Capacity];",
    "private int activeSlot = -1;",
    "private void ExpireDownloads()",
    "if (found >= 0 && found == activeSlot) return false;",
    "if (found >= 0 && cooling[found])",
    "if (found < 0 && free < 0)",
    "string prefix = searchURL_movies.Get();",
    'if (query.Contains("&") || query.Contains("#")) return "";',
    "if (value.TokenType != TokenType.Double) continue;",
    "string.IsNullOrEmpty(pool[slot].Get())",
    'SetStatus(shown == 1 ? "1 result" : shown + " results");',
    "private bool AcceptsReply(IVRCStringDownload result)",
    "void Update()",
    "if (receivedData.TokenType != TokenType.DataDictionary)",
    "if (raw >= 0 && raw <= 1e6)",
    "int poolLength = pool == null ? 0 : pool.Length;",
    "if (query.Length == 0)",
    "if (SearchInputField == null) return;",
    "private void SetStatus(string text)",
    "if (throbber != null) throbber.SetActive(false);",
]

# If any of these is present, the source is an older or partial patch.
FORBIDDEN = [
    "?input=",
    "requestInFlight",
    "pendingRequest",
    "timedOutValid",
    "requestStartedAt",
    "urlsArray.vrcurls_pool.Length",
    "int vrcurl_id = (int)value.Double",
    'Debug.Log("String downloaded successfully: " + result.Result);',
    'resultsInfoText.text = "";',
    "Still waiting for the provider.",
]

REGION_A_OLD = '''        private int mode = 0; // 0 - movies, 1 - tv, 2 - anime
        private VRCUrl searchURL_movies = new VRCUrl("https://vrc.nya.llc/v1/mov/search?input=                        Movie Search →   ");
        private VRCUrl searchURL_tv = new VRCUrl("https://vrc.nya.llc/v1/tv/search?input=                        TV Search →   ");
        private VRCUrl searchURL_anime = new VRCUrl("https://vrc.nya.llc/v1/anime/search?input=                        Anime Search →   ");
'''

REGION_A_NEW = '''        private int mode = 0; // 0 - movies, 1 - tv, 2 - anime
        // Patched by Afterglow: the live Nya API expects ?q= with an empty
        // initial value. The panel's "Search..." label is the visible hint.
        private VRCUrl searchURL_movies = new VRCUrl("https://vrc.nya.llc/v1/mov/search?q=");
        private VRCUrl searchURL_tv = new VRCUrl("https://vrc.nya.llc/v1/tv/search?q=");
        private VRCUrl searchURL_anime = new VRCUrl("https://vrc.nya.llc/v1/anime/search?q=");

        // Patched request state: one request at a time, ownership checks,
        // a deadline, and bounded handling of late replies.
        private VRCUrl pendingRequest = new VRCUrl("");
        private bool requestInFlight = false;
        private int activeCategory = -1;
        private float requestStartedAt = 0f;
        private const float RequestTimeoutSeconds = 150f;
        private const float SameUrlRetryDelaySeconds = 30f;
        private VRCUrl timedOutUrl = new VRCUrl("");
        private float timedOutAt = -10000f;
        private bool timedOutValid = false;
'''

REGION_B_OLD = '''        public void Movies()
        {
            Debug.Log("Movies button clicked");
            if (InfoPanel != null)
            {
                InfoPanel.SetActive(false);
            }

            mode = 0;

            UpdateSearchInputField();


            resultsInfoText.text = "";
            ClearScrollviewContent();

            throbber.SetActive(true);
            VRCStringDownloader.LoadUrl(moviesTopURL, (IUdonEventReceiver)this);
        }

        public void TV()
        {
            Debug.Log("TV button clicked");
            if (InfoPanel != null)
            {
                InfoPanel.SetActive(false);
            }

            mode = 1;

            UpdateSearchInputField();

            resultsInfoText.text = "";
            ClearScrollviewContent();

            throbber.SetActive(true);
            VRCStringDownloader.LoadUrl(tvTopURL, (IUdonEventReceiver)this);
        }

        public void Anime()
        {
            Debug.Log("Anime button clicked");
            if (InfoPanel != null)
            {
                InfoPanel.SetActive(false);
            }

            mode = 2;

            UpdateSearchInputField();

            resultsInfoText.text = "";
            ClearScrollviewContent();

            throbber.SetActive(true);
            VRCStringDownloader.LoadUrl(animeTopURL, (IUdonEventReceiver)this);
        }

        public void Search()
        {
            Debug.Log("Search button clicked");

            VRCUrl searchURL = SearchInputField.GetUrl();

            throbber.SetActive(true);
            ClearScrollviewContent();

            VRCStringDownloader.LoadUrl(searchURL, (IUdonEventReceiver)this);

            UpdateSearchInputField();
        }
'''

REGION_B_NEW = '''        public void Movies()
        {
            SelectCategory(0, moviesTopURL);
        }

        public void TV()
        {
            SelectCategory(1, tvTopURL);
        }

        public void Anime()
        {
            SelectCategory(2, animeTopURL);
        }

        public void Search()
        {
            if (SearchInputField == null) return;

            VRCUrl searchURL = SearchInputField.GetUrl();
            if (searchURL == null) return;

            string query = QueryOf(searchURL);
            if (query.Length == 0)
            {
                SetStatus("Type a title to search.");
                return;
            }

            if (!StartRequest(searchURL, mode)) return;

            UpdateSearchInputField();
        }

        // ---- patched request admission ----

        private void SelectCategory(int category, VRCUrl topUrl)
        {
            // A repeated click on the category that is already loading must not
            // restart the request or clear the spinner.
            if (requestInFlight && category == activeCategory) return;

            mode = category;
            UpdateSearchInputField();

            if (InfoPanel != null)
            {
                InfoPanel.SetActive(false);
            }

            StartRequest(topUrl, category);
        }

        private bool StartRequest(VRCUrl url, int category)
        {
            if (url == null) return false;
            string target = url.Get();
            if (target == null || target == "") return false;

            if (requestInFlight)
            {
                if (pendingRequest != null && pendingRequest.Get() == target) return false;
                // Supersede: the older reply is now stale.
                requestInFlight = false;
            }

            if (timedOutValid && timedOutUrl.Get() == target
                && (Time.time - timedOutAt) < SameUrlRetryDelaySeconds)
            {
                SetStatus("Still waiting for the provider. Try again shortly.");
                return false;
            }

            ResetResults();

            requestInFlight = true;
            pendingRequest = url;
            activeCategory = category;
            requestStartedAt = Time.time;

            if (throbber != null) throbber.SetActive(true);
            VRCStringDownloader.LoadUrl(url, (IUdonEventReceiver)this);
            return true;
        }

        private string QueryOf(VRCUrl url)
        {
            if (url == null) return "";
            string s = url.Get();
            if (s == null) return "";
            int q = s.IndexOf("?");
            if (q < 0) return "";
            int eq = s.IndexOf("=");
            if (eq < q) return "";
            if (eq + 1 >= s.Length) return "";
            return s.Substring(eq + 1);
        }

        void Update()
        {
            if (!requestInFlight) return;
            if ((Time.time - requestStartedAt) < RequestTimeoutSeconds) return;

            // No callback arrived. Release the panel and remember the URL so a
            // late reply cannot be mistaken for the next request.
            requestInFlight = false;
            timedOutValid = true;
            timedOutUrl = pendingRequest;
            timedOutAt = Time.time;
            pendingRequest = null;
            activeCategory = -1;

            if (throbber != null) throbber.SetActive(false);
            SetStatus("Request timed out. Try again.");
        }
'''

REGION_C_OLD = '''        void UpdateSearchInputField()
        {
            if (mode == 0)
            {
                SearchInputField.SetUrl(searchURL_movies);
            }
            else if (mode == 1)
            {
                SearchInputField.SetUrl(searchURL_tv);
            }
            else if (mode == 2)
            {
                SearchInputField.SetUrl(searchURL_anime);
            }
        }

        public void ClearScrollviewContent()
        {
            foreach (GameObject obj in searchResultsCache)
            {
                Destroy(obj);
            }
            ResultsScrollbar.value = 1;
            searchResultsCache = searchResultsCache.Resize(0);
            throbber.SetActive(false);
            resultsInfoText.text = "";
        }
'''

REGION_C_NEW = '''        void UpdateSearchInputField()
        {
            if (SearchInputField == null) return;
            if (mode == 0)
            {
                SearchInputField.SetUrl(searchURL_movies);
            }
            else if (mode == 1)
            {
                SearchInputField.SetUrl(searchURL_tv);
            }
            else if (mode == 2)
            {
                SearchInputField.SetUrl(searchURL_anime);
            }
        }

        public void ClearScrollviewContent()
        {
            ResetResults();
            if (throbber != null) throbber.SetActive(false);
        }

        private void ResetResults()
        {
            if (searchResultsCache != null)
            {
                foreach (GameObject obj in searchResultsCache)
                {
                    if (obj != null) Destroy(obj);
                }
            }
            if (ResultsScrollbar != null) ResultsScrollbar.value = 1;
            searchResultsCache = searchResultsCache.Resize(0);
            SetStatus("");
        }

        private void SetStatus(string text)
        {
            if (resultsInfoText != null) resultsInfoText.text = text;
        }
'''

REGION_D_OLD = '''        public override void OnStringLoadSuccess(IVRCStringDownload result)
        {
            Debug.Log("String downloaded successfully: " + result.Result);

            ClearScrollviewContent();

            DataToken ReceivedData;
            if (VRCJson.TryDeserializeFromJson(result.Result, out DataToken deserializedData))
            {
                ReceivedData = deserializedData;
            }
            else
            {
                Debug.Log($"JSON Deserialization error message: {deserializedData}");
                throbber.SetActive(false);
                resultsInfoText.text = "API Error";
                return;
            }

            // Extract data
            DataToken ResultsData;
            if (ReceivedData.DataDictionary.TryGetValue("results", TokenType.DataList, out DataToken ResultsDataToken))
            {
                ResultsData = ResultsDataToken;
            }
            else
            {
                Debug.Log("JSON doesn't contain Results object");
                throbber.SetActive(false);
                resultsInfoText.text = "API Error";
                return;
            }
            if (ResultsData.DataList.ToArray().Length == 0)
            {
                Debug.Log("JSON doesn't contain any results (nothing found)");
                throbber.SetActive(false);
                resultsInfoText.text = "No results found";
                return;
            }

            throbber.SetActive(false);

            // Creating UI elements for each result
            foreach (DataToken token in ResultsData.DataList.ToArray())
            {

                GameObject _newSearchRes = Instantiate(searchResultTemplate, searchResultParent);
                NyaResult _res = _newSearchRes.GetComponent<NyaResult>();


                if (token.DataDictionary.TryGetValue("vrcurl", TokenType.Double, out DataToken value))
                {
                    int vrcurl_id = (int)value.Double;

                    _res.url = urlsArray.vrcurls_pool[vrcurl_id];
                }
                _res.UpdateDataToken(token);

                _res.UiController = VideoPlayerUIController;
                _res.UrlInputField = UrlInputField;

                _res.ResultsManager = this;

                // Display it!
                _newSearchRes.SetActive(true);

                // Cache them so we can destroy them later uwu
                searchResultsCache = searchResultsCache.Add(_newSearchRes);

            }
        }

        public override void OnStringLoadError(IVRCStringDownload result)
        {
            Debug.LogError("Failed to download string: " + result.Error);
        }
'''

REGION_D_NEW = '''        public override void OnStringLoadSuccess(IVRCStringDownload result)
        {
            // Only the request we are waiting for may update the list. This
            // rejects stale, foreign and post-timeout replies.
            if (!AcceptsReply(result)) return;
            requestInFlight = false;

            int length = result.Result == null ? 0 : result.Result.Length;
            Debug.Log("String downloaded: " + length + " chars");

            if (throbber != null) throbber.SetActive(false);
            ResetResults();

            DataToken receivedData;
            if (!VRCJson.TryDeserializeFromJson(result.Result, out receivedData))
            {
                Debug.Log("JSON deserialization failed");
                SetStatus("API error");
                return;
            }

            // A JSON array or scalar root is not an object; never touch
            // DataDictionary on it.
            if (receivedData.TokenType != TokenType.DataDictionary)
            {
                Debug.Log("Response root is not an object");
                SetStatus("Unexpected response");
                return;
            }

            DataToken resultsData;
            if (!receivedData.DataDictionary.TryGetValue("results", TokenType.DataList, out resultsData))
            {
                Debug.Log("Response has no results list");
                SetStatus("Unexpected response");
                return;
            }

            DataToken[] items = resultsData.DataList.ToArray();
            if (items.Length == 0)
            {
                SetStatus("No results found");
                return;
            }

            if (searchResultTemplate == null || searchResultParent == null || urlsArray == null)
            {
                Debug.LogError("MediaUI result template, parent or URL pool missing");
                SetStatus("Setup error");
                return;
            }

            VRCUrl[] pool = urlsArray.vrcurls_pool;
            int poolLength = pool == null ? 0 : pool.Length;

            int shown = 0;
            for (int i = 0; i < items.Length; i++)
            {
                DataToken token = items[i];
                if (token.TokenType != TokenType.DataDictionary) continue;

                DataDictionary entry = token.DataDictionary;

                bool hasSlot = false;
                int slot = -1;
                if (entry.TryGetValue("vrcurl", TokenType.Double, out DataToken value))
                {
                    hasSlot = true;
                    double raw = value.Double;
                    // Reject fractions, negatives and out-of-range IDs before
                    // indexing. A truncated 1.5 must never select slot 1.
                    if (raw >= 0 && raw <= 1e6)
                    {
                        int candidate = (int)raw;
                        if ((double)candidate == raw) slot = candidate;
                    }
                }

                if (hasSlot && (slot < 0 || slot >= poolLength || pool[slot] == null))
                {
                    // Malformed playable entry: skip it rather than select the
                    // wrong video. Entries without vrcurl still open details.
                    continue;
                }

                GameObject newResult = Instantiate(searchResultTemplate, searchResultParent);
                if (newResult == null) continue;
                NyaResult res = newResult.GetComponent<NyaResult>();
                if (res == null) { Destroy(newResult); continue; }

                if (slot >= 0) res.url = pool[slot];

                res.UpdateDataToken(token);
                res.UiController = VideoPlayerUIController;
                res.UrlInputField = UrlInputField;
                res.ResultsManager = this;

                newResult.SetActive(true);
                searchResultsCache = searchResultsCache.Add(newResult);
                shown++;
            }

            if (shown == 0)
            {
                SetStatus("No playable results");
                return;
            }

            SetStatus(shown + " results");
        }

        public override void OnStringLoadError(IVRCStringDownload result)
        {
            // An unrelated failure must not cancel the pending request.
            if (!AcceptsReply(result))
            {
                Debug.LogError("Ignoring unrelated download failure");
                return;
            }

            requestInFlight = false;
            if (throbber != null) throbber.SetActive(false);

            SetStatus("Network error. Try again.");
            Debug.LogError("String download failed: " + (result == null ? "null" : result.Error));
        }

        private bool AcceptsReply(IVRCStringDownload result)
        {
            if (result == null) return false;
            if (!requestInFlight) return false;
            if (pendingRequest == null) return false;

            string pending = pendingRequest.Get();
            if (pending == null || pending == "") return false;

            string arrived = result.Url == null ? null : result.Url.Get();
            if (arrived == null || arrived != pending) return false;

            // A reply after the deadline belongs to an abandoned request.
            if ((Time.time - requestStartedAt) > RequestTimeoutSeconds) return false;
            return true;
        }
'''

REGIONS = [
    ("search URLs and request state", REGION_A_OLD, REGION_A_NEW),
    ("category and search admission", REGION_B_OLD, REGION_B_NEW),
    ("input field and result reset", REGION_C_OLD, REGION_C_NEW),
    ("success and error handlers", REGION_D_OLD, REGION_D_NEW),
]

# Stage 2: applied to the stage-1 output. Filled by Tools/mediaui-stage2-data.py
# from the independently tested reference; every anchor must occur exactly once.
STAGE2 = [
    ('request table fields', '        // Patched request state: one request at a time, ownership checks,\n        // a deadline, and bounded handling of late replies.\n        private VRCUrl pendingRequest = new VRCUrl("");\n        private bool requestInFlight = false;\n        private int activeCategory = -1;\n        private float requestStartedAt = 0f;\n        private const float RequestTimeoutSeconds = 150f;\n        private const float SameUrlRetryDelaySeconds = 30f;\n        private VRCUrl timedOutUrl = new VRCUrl("");\n        private float timedOutAt = -10000f;\n        private bool timedOutValid = false;\n\n', '        // Patched request state: one request at a time, ownership checks,\n        // a deadline, and bounded handling of late replies.\n        // Track detached downloads until their callback or timeout. A return to\n        // the same URL adopts its in-flight request without moving the deadline.\n        private const int Capacity = 12;\n        private const float RequestTimeoutSeconds = 150f;\n        private const float SameUrlRetryDelaySeconds = 30f;\n        private string[] keys = new string[Capacity];\n        private float[] deadlines = new float[Capacity];\n        private bool[] cooling = new bool[Capacity];\n        private int activeSlot = -1;\n        private int activeCategory = -1;\n\n'),
    ('category admission and request table', '        private void SelectCategory(int category, VRCUrl topUrl)\n        {\n            // A repeated click on the category that is already loading must not\n            // restart the request or clear the spinner.\n            if (requestInFlight && category == activeCategory) return;\n\n            mode = category;\n            UpdateSearchInputField();\n\n            if (InfoPanel != null)\n            {\n                InfoPanel.SetActive(false);\n            }\n\n            StartRequest(topUrl, category);\n        }\n\n        private bool StartRequest(VRCUrl url, int category)\n        {\n            if (url == null) return false;\n            string target = url.Get();\n            if (target == null || target == "") return false;\n\n            if (requestInFlight)\n            {\n                if (pendingRequest != null && pendingRequest.Get() == target) return false;\n                // Supersede: the older reply is now stale.\n                requestInFlight = false;\n            }\n\n            if (timedOutValid && timedOutUrl.Get() == target\n                && (Time.time - timedOutAt) < SameUrlRetryDelaySeconds)\n            {\n                SetStatus("Still waiting for the provider. Try again shortly.");\n                return false;\n            }\n\n            ResetResults();\n\n            requestInFlight = true;\n            pendingRequest = url;\n            activeCategory = category;\n            requestStartedAt = Time.time;\n\n            if (throbber != null) throbber.SetActive(true);\n            VRCStringDownloader.LoadUrl(url, (IUdonEventReceiver)this);\n            return true;\n        }\n\n        private string QueryOf(VRCUrl url)\n        {\n            if (url == null) return "";\n            string s = url.Get();\n            if (s == null) return "";\n            int q = s.IndexOf("?");\n            if (q < 0) return "";\n            int eq = s.IndexOf("=");\n            if (eq < q) return "";\n            if (eq + 1 >= s.Length) return "";\n            return s.Substring(eq + 1);\n        }\n\n        void Update()\n        {\n            if (!requestInFlight) return;\n            if ((Time.time - requestStartedAt) < RequestTimeoutSeconds) return;\n\n            // No callback arrived. Release the panel and remember the URL so a\n            // late reply cannot be mistaken for the next request.\n            requestInFlight = false;\n            timedOutValid = true;\n            timedOutUrl = pendingRequest;\n            timedOutAt = Time.time;\n            pendingRequest = null;\n            activeCategory = -1;\n\n            if (throbber != null) throbber.SetActive(false);\n            SetStatus("Request timed out. Try again.");\n        }\n\n', '        private void SelectCategory(int category, VRCUrl topUrl)\n        {\n            if (activeSlot >= 0 && category == activeCategory) return;\n            if (!StartRequest(topUrl, category)) return;\n            mode = category;\n            UpdateSearchInputField();\n            if (InfoPanel != null) InfoPanel.SetActive(false);\n        }\n\n        private bool StartRequest(VRCUrl url, int category)\n        {\n            if (url == null) return false;\n            string target = url.Get();\n            if (string.IsNullOrEmpty(target)) return false;\n            ExpireDownloads();\n            int free = -1;\n            int found = -1;\n            for (int i = 0; i < Capacity; i++)\n            {\n                if (keys[i] == target) { found = i; break; }\n                if (free < 0 && string.IsNullOrEmpty(keys[i])) free = i;\n            }\n            if (found >= 0 && found == activeSlot) return false;\n            if (found >= 0 && cooling[found])\n            {\n                if (activeSlot < 0) SetStatus("Please wait before retrying this title.");\n                return false;\n            }\n            if (found < 0 && free < 0)\n            {\n                if (activeSlot < 0) SetStatus("Waiting for earlier searches. Please try again shortly.");\n                return false;\n            }\n\n            // No state or UI change on rejected admission.\n            bool send = found < 0;\n            if (send)\n            {\n                found = free;\n                keys[found] = target;\n                deadlines[found] = Time.time + RequestTimeoutSeconds;\n                cooling[found] = false;\n            }\n            activeSlot = found;\n            activeCategory = category;\n            ResetResults();\n            if (throbber != null) throbber.SetActive(true);\n            if (send) VRCStringDownloader.LoadUrl(url, (IUdonEventReceiver)this);\n            return true;\n        }\n\n        private string QueryOf(VRCUrl url)\n        {\n            if (url == null) return "";\n            string s = url.Get();\n            string prefix = searchURL_movies.Get();\n            if (mode == 1) prefix = searchURL_tv.Get();\n            if (mode == 2) prefix = searchURL_anime.Get();\n            if (string.IsNullOrEmpty(s) || s.Length <= prefix.Length ||\n                s.Substring(0, prefix.Length) != prefix) return "";\n            string query = s.Substring(prefix.Length);\n            if (query.Contains("&") || query.Contains("#")) return "";\n            if (query.Replace("+", " ").Replace("%20", " ").Trim().Length == 0) return "";\n            return query;\n        }\n\n        void Update()\n        {\n            if (activeSlot >= 0 && Time.time >= deadlines[activeSlot]) ExpireDownloads();\n        }\n\n        private void ExpireDownloads()\n        {\n            for (int i = 0; i < Capacity; i++)\n            {\n                if (string.IsNullOrEmpty(keys[i]) || Time.time < deadlines[i]) continue;\n                if (cooling[i])\n                {\n                    keys[i] = "";\n                    cooling[i] = false;\n                    continue;\n                }\n                cooling[i] = true;\n                deadlines[i] = Time.time + SameUrlRetryDelaySeconds;\n                if (activeSlot != i) continue;\n                activeSlot = -1;\n                activeCategory = -1;\n                if (throbber != null) throbber.SetActive(false);\n                SetStatus("Request timed out. Try again in 30 seconds.");\n            }\n        }\n\n'),
    ('reply ownership', '        private bool AcceptsReply(IVRCStringDownload result)\n        {\n            if (result == null) return false;\n            if (!requestInFlight) return false;\n            if (pendingRequest == null) return false;\n\n            string pending = pendingRequest.Get();\n            if (pending == null || pending == "") return false;\n\n            string arrived = result.Url == null ? null : result.Url.Get();\n            if (arrived == null || arrived != pending) return false;\n\n            // A reply after the deadline belongs to an abandoned request.\n            if ((Time.time - requestStartedAt) > RequestTimeoutSeconds) return false;\n            return true;\n        }\n', '        private bool AcceptsReply(IVRCStringDownload result)\n        {\n            if (result == null || result.Url == null) return false;\n            string arrived = result.Url.Get();\n            if (string.IsNullOrEmpty(arrived)) return false;\n            ExpireDownloads();\n            for (int i = 0; i < Capacity; i++)\n            {\n                if (keys[i] != arrived) continue;\n                if (cooling[i]) return false;\n                keys[i] = "";\n                if (activeSlot != i) return false;\n                activeSlot = -1;\n                activeCategory = -1;\n                return true;\n            }\n            return false;\n        }\n'),
    ('drop stage-1 in-flight clear on success', '            if (!AcceptsReply(result)) return;\n            requestInFlight = false;\n', '            if (!AcceptsReply(result)) return;\n'),
    ('typed vrcurl lookup', '                if (entry.TryGetValue("vrcurl", TokenType.Double, out DataToken value))\n                {\n', '                if (entry.TryGetValue("vrcurl", out DataToken value))\n                {\n                    if (value.TokenType != TokenType.Double) continue;\n'),
    ('empty playable URL', 'slot >= poolLength || pool[slot] == null)', 'slot >= poolLength || pool[slot] == null || string.IsNullOrEmpty(pool[slot].Get()))'),
    ('singular result count', 'SetStatus(shown + " results");', 'SetStatus(shown == 1 ? "1 result" : shown + " results");'),
    ('drop stage-1 in-flight clear on error', '            requestInFlight = false;\n            if (throbber != null) throbber.SetActive(false);\n\n            SetStatus("Network error. Try again.");', '            if (throbber != null) throbber.SetActive(false);\n\n            SetStatus("Network error. Try again.");'),
]


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def validate(text: str):
    """Return (ok, reason). Strict: the search contract AND both stages' repairs."""
    for marker in FORBIDDEN:
        if marker in text:
            return False, f"source still contains {marker!r}"

    matches = list(SEARCH_RE.finditer(text))
    if len(matches) != 3:
        return False, f"expected 3 search definitions, found {len(matches)}"
    seen = set()
    for m in matches:
        name, cat = m.group(1), m.group(3)
        if name not in EXPECTED:
            return False, f"unexpected definition {name}"
        if EXPECTED[name] != cat:
            return False, f"{name} points at /{cat}/, expected /{EXPECTED[name]}/"
        if name in seen:
            return False, f"duplicate definition {name}"
        seen.add(name)
    if seen != set(EXPECTED):
        return False, "missing definitions: " + ", ".join(sorted(set(EXPECTED) - seen))
    all_defs = re.findall(r"private\s+VRCUrl\s+(searchURL_\w+)\s*=", text)
    if len(all_defs) != 3:
        return False, f"expected exactly 3 searchURL_* definitions, found {len(all_defs)}"

    missing = [m for m in REQUIRED if m not in text]
    if missing:
        return False, "missing runtime repair(s): " + "; ".join(missing)
    return True, "ok"


def classify(raw: bytes, text: str):
    digest = sha256_bytes(raw)
    if validate(text)[0]:
        return "patched", digest
    if digest == PRISTINE_SHA256:
        return "pristine", digest
    if digest == CANDIDATE_SHA256:
        return "candidate", digest
    if digest == EARLIER_PATCHED_SHA256:
        return "earlier-patched", digest
    return "unknown", digest


def apply(text: str) -> str:
    out = text
    for label, old, new in REGIONS:
        count = out.count(old)
        if count != 1:
            raise SystemExit(f"FAIL stage 1 anchor {label!r} occurs {count} times, expected 1")
        out = out.replace(old, new)
    for label, old, new in STAGE2:
        count = out.count(old)
        if count != 1:
            raise SystemExit(f"FAIL stage 2 anchor {label!r} occurs {count} times, expected 1")
        out = out.replace(old, new)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("project", nargs="?", default=".")
    ap.add_argument("--check", action="store_true", help="validate only, do not write")
    ap.add_argument("--rollback", action="store_true", help="restore the saved pristine file")
    ap.add_argument("--force", action="store_true", help="allow an unknown source (advanced)")
    args = ap.parse_args()

    root = Path(args.project).resolve()
    package = root / "Packages/gay.arti.mediaui"
    source = root / SOURCE
    backup = root / BACKUP
    manifest_path = root / MANIFEST

    if not (package / "package.json").is_file():
        print(f"FAIL MediaUI package not found at {package}")
        return 2
    version = json.loads((package / "package.json").read_text(encoding="utf-8")).get("version")
    if version != EXPECTED_VERSION:
        print(f"FAIL MediaUI version is {version!r}; this patch is for {EXPECTED_VERSION}.")
        return 2
    if not source.is_file():
        print(f"FAIL Source not found at {source}")
        return 2

    raw = source.read_bytes()
    text = raw.decode("utf-8")
    state, digest = classify(raw, text)

    if args.rollback:
        if not backup.is_file():
            print("FAIL no rollback copy found")
            return 2
        backup_raw = backup.read_bytes()
        backup_digest = sha256_bytes(backup_raw)
        if backup_digest != PRISTINE_SHA256:
            print(f"FAIL rollback copy digest is {backup_digest}, expected the pristine 0.8.0 file")
            print("     Refusing to restore an unverified backup.")
            return 2
        if state == "unknown":
            print("FAIL current source is not a recognised Afterglow state")
            print("     Refusing to overwrite unrecognised edits. Restore the file manually.")
            return 2
        source.write_bytes(backup_raw)
        if manifest_path.is_file():
            manifest_path.unlink()
        print(f"ROLLED BACK {SOURCE}")
        print(f"  restored sha256 {backup_digest}")
        return 0

    if args.check:
        print(f"{state}: {digest}")
        if state == "patched":
            print("OK complete patch verified (search contract + both stages' repairs)")
            return 0
        if state == "pristine":
            print("FAIL pristine 0.8.0 is not patched")
            return 1
        if state == "candidate":
            print("FAIL stage-1 candidate detected; run without --check to apply stage 2")
            return 1
        if state == "earlier-patched":
            print("FAIL earlier patch detected; run without --check to migrate")
            return 1
        ok, reason = validate(text)
        print(f"FAIL unknown source: {reason}")
        return 1

    if state == "patched":
        print(f"OK already patched | {SOURCE}")
        print(f"  sha256 {digest}")
        return 0

    if state in ("earlier-patched", "candidate"):
        from_state = state
        if not backup.is_file() or sha256_bytes(backup.read_bytes()) != PRISTINE_SHA256:
            print(f"FAIL {from_state} manager found but no verified pristine backup")
            print("     Reinstall MediaUI 0.8.0, then run this patch.")
            return 2
        raw = backup.read_bytes()
        text = raw.decode("utf-8")
        state, digest = "pristine", PRISTINE_SHA256
        print(f"Migrating from the {from_state} state via the pristine backup.")

    if state == "unknown":
        if not args.force:
            ok, reason = validate(text)
            print(f"FAIL unknown source ({reason}); digest {digest}")
            print("     This patch only applies to the exact 0.8.0 file, a known")
            print("     Afterglow state, or its own output. Reinstall the package or")
            print("     pass --force to apply to an edited file (not recommended).")
            return 2

    patched = apply(text)
    ok, reason = validate(patched)
    if not ok:
        print(f"FAIL patched result did not validate: {reason}")
        return 2

    if not backup.is_file():
        backup.write_bytes(raw)
    elif sha256_bytes(backup.read_bytes()) != PRISTINE_SHA256:
        print("FAIL existing backup is not the pristine 0.8.0 file; refusing to overwrite it")
        return 2

    tmp = source.with_suffix(source.suffix + ".tmp")
    tmp.write_text(patched, encoding="utf-8")
    os.replace(tmp, source)

    manifest = {
        "package": "gay.arti.mediaui",
        "version": EXPECTED_VERSION,
        "upstream_zip_sha256": EXPECTED_ZIP_SHA256,
        "pristine_sha256": PRISTINE_SHA256,
        "backup_sha256": sha256_bytes(backup.read_bytes()),
        "source": SOURCE.as_posix(),
        "patched_source_sha256": sha256_bytes(patched.encode("utf-8")),
        "backup": BACKUP.as_posix(),
        "regions": [label for label, _, _ in REGIONS],
        "stage2_regions": [label for label, _, _ in STAGE2],
        "runtime_repairs": REQUIRED,
        "applied_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    print(f"PATCHED {SOURCE}")
    print(f"  pristine sha256 {PRISTINE_SHA256}")
    print(f"  patched  sha256 {manifest['patched_source_sha256']}")
    print(f"  backup   {backup}")
    print(f"  manifest {manifest_path}")
    print("Reimport the project before running the editor checks.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
