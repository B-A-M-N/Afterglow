// AI-assisted source. Local controls and external source selection. Playback belongs to the SDK prefab.
using UdonSharp;
using UnityEngine;
using UnityEngine.UI;
using VRC.SDKBase;
using VRC.SDK3.Components;
using VRC.Udon;
using VRC.SDK3.Data;
using VRC.SDK3.StringLoading;
using VRC.Udon.Common.Interfaces;

[UdonBehaviourSyncMode(BehaviourSyncMode.None)]
public class AfterglowView : UdonSharpBehaviour
{
    public Transform stage;
    public Text positionLabel;
    public Text gestureLabel;
    public Text muteLabel;
    public AudioSource[] speakers;
    public bool allowKeyboard = true;
    public bool handsEnabled = false;
    [Range(1.3f, 4f)] public float distance = 2.25f;

    private Vector3 homePosition;
    private Vector3 homeScale;
    private Quaternion homeRotation;
    private float scale = 1f;
    private bool[] mutedBefore;
    private bool muted;
    private bool held;
    private float holdTime;
    private float summonAt;
    private float nextSample;

    // Selection is local. Only an explicit Play request is sent to the SDK's sync graph.
    public GameObject catalogPanel;
    public VRCUrlInputField mediaInput;
    public UdonBehaviour mediaGraph;
    public UdonBehaviour playerFeedback;
    public string submitEvent;
    public string[] sourceNames;
    public VRCUrl[] sourceUrls;
    public VRCUrl searchPrefix;
    public Text[] sourceRows;
    public Text sourceStatus;
    public Text sourcePage;
    public InputField sourceFilter;

    private int[] matches = new int[256];
    private int matchCount;
    private int first;
    private int chosen = -1;
    private float nextRequest;

    public void ToggleSources()
    {
        if (catalogPanel == null) return;
        if (catalogPanel.activeSelf) { catalogPanel.SetActive(false); return; }
        CloseMovies();
        catalogPanel.SetActive(true);
        FilterSources();
    }

    public void FilterSources()
    {
        if (sourceRows == null || sourceFilter == null || sourceNames == null || sourceUrls == null) return;
        string term = sourceFilter.text.Trim().ToLower();
        matchCount = 0;
        first = 0;
        int limit = Mathf.Min(256, Mathf.Min(sourceNames.Length, sourceUrls.Length));
        for (int i = 0; i < limit; i++)
        {
            if (string.IsNullOrEmpty(sourceNames[i]) || !Utilities.IsValid(sourceUrls[i])) continue;
            if (string.IsNullOrEmpty(sourceUrls[i].Get())) continue;
            if (term.Length == 0 || sourceNames[i].ToLower().Contains(term))
            {
                matches[matchCount] = i;
                matchCount++;
            }
        }
        ShowPage();
    }

    public void ResetSources()
    {
        if (sourceFilter != null) sourceFilter.text = "";
        FilterSources();
    }

    private void ShowPage()
    {
        chosen = -1;
        DrawSources();
        sourceStatus.text = matchCount == 0 ? "Clear the filter or use the player's URL field." : "Choose a title, then press Play for room.";
    }

    private void DrawSources()
    {
        int end = Mathf.Min(first + 4, matchCount);
        for (int r = 0; r < 4; r++)
        {
            Text line = sourceRows[r];
            line.text = "";
            if (first + r < end)
            {
                int index = matches[first + r];
                line.text = (index == chosen ? ">  " : "") + (first + r + 1).ToString() + "    " + sourceNames[index];
            }
            line.transform.parent.gameObject.SetActive(first + r < end);
        }
        sourcePage.text = matchCount == 0 ? "No matches" : (first + 1).ToString() + " - " + end.ToString() + "  /  " + matchCount.ToString();
    }

    public void SourcesBack()
    {
        if (first >= 4) { first -= 4; ShowPage(); }
    }
    public void SourcesNext()
    {
        if (first + 4 < matchCount) { first += 4; ShowPage(); }
    }
    public void ChooseFirst() { Choose(0); }
    public void ChooseSecond() { Choose(1); }
    public void ChooseThird() { Choose(2); }
    public void ChooseFourth() { Choose(3); }

    private void Choose(int row)
    {
        if (first + row >= matchCount) return;
        chosen = matches[first + row];
        DrawSources();
        string host = sourceUrls[chosen].Get();
        if (host.StartsWith("https://")) host = host.Substring(8);
        int slash = host.IndexOf("/");
        if (slash >= 0) host = host.Substring(0, slash);
        sourceStatus.text = sourceNames[chosen] + "  /  " + host;
    }

    // VRChat accepts runtime URL edits from a person. Never synthesize a VRCUrl in Udon.
    public void PrepareSearch()
    {
        if (mediaInput == null || mediaGraph == null || !Utilities.IsValid(searchPrefix))
        { sourceStatus.text = "Search unavailable. Check the SDK field and provider prefix."; return; }
        if (Time.time < nextRequest) { sourceStatus.text = "Wait five seconds after the previous request."; return; }
        mediaInput.SetUrl(searchPrefix);
        catalogPanel.SetActive(false);
    }

    public void PlaySource()
    {
        if (chosen < 0) { sourceStatus.text = "Select a title first."; return; }
        string error = SubmitToRoom(sourceUrls[chosen]);
        if (error != "") { sourceStatus.text = error; return; }
        catalogPanel.SetActive(false);
        chosen = -1;
    }

    // Optional provider panels. Use the normal VRChat client for each explicit request.
    public GameObject moviePanel;
    public VRCUrlInputField movieQuery;
    public VRCUrl moviePrefix;
    public VRCUrl controlUrl;
    [HideInInspector] public VRCUrl[] movieSelections;
    [HideInInspector] public VRCUrl[] moviePlayback;
    public Text[] movieRows;
    public Text movieStatus;
    public Text moviePage;
    public Text moviePlayLabel;
    public Text providerNotice;
    public bool acceptMediaUI;
    private const int MovieLimit = 50;
    private const int PageSize = 5;
    private string[] movieTitles = new string[MovieLimit];
    private string[] movieYears = new string[MovieLimit];
    private int movieCount;
    private int lastMovie;
    private int movieStart;
    private int selectedMovie = -1;
    private int issuedSlot = -1;
    private float validUntil;
    private string searched = "";
    private float nextLookup;
    private float waitUntil;
    private int pending;
    private string requesting = "";
    private bool cancelled;
    private bool timeoutShown;
    private string retiredA = "";
    private string retiredB = "";
    private float providerCooldown;
    private float clearNoticeAt;

    private void NotifyProvider(string message)
    {
        if (providerNotice != null)
        {
            providerNotice.text = message;
            clearNoticeAt = Time.time + 9f;
        }
    }

    private void ClearMovies()
    {
        selectedMovie = -1;
        issuedSlot = -1;
        searched = "";
        movieStart = 0;
        movieCount = 0;
        lastMovie = -1;
        for (int i = 0; i < MovieLimit; i++)
        {
            movieTitles[i] = "";
            movieYears[i] = "";
        }
        DrawMovies();
    }

    private void DrawMovies()
    {
        moviePlayLabel.text = issuedSlot >= 0 ? "Play for room" : "Check title";
        for (int i = 0; i < PageSize; i++)
        {
            string title = movieTitles[movieStart+i];
            Text row = movieRows[i];
            string year = movieYears[movieStart+i];
            row.text = (selectedMovie == movieStart+i ? ">  " : "") + title + (string.IsNullOrEmpty(year) ? "" : "  (" + year + ")");
            row.transform.parent.gameObject.SetActive(!string.IsNullOrEmpty(title));
        }
        moviePage.text = movieCount == 0 ? "No results" : (movieStart / PageSize + 1).ToString() + " / " + (lastMovie / PageSize + 1).ToString();
    }

    private void CloseMovies()
    {
        if (moviePanel == null) return;
        if (pending != 0) cancelled = true;
        moviePanel.SetActive(false);
        ClearMovies();
    }

    public void ToggleMovies()
    {
        if (moviePanel == null) return;
        if (moviePanel.activeSelf) { CloseMovies(); return; }
        catalogPanel.SetActive(false);
        moviePanel.SetActive(true);
        ClearMovies();
        movieQuery.SetUrl(moviePrefix);
        movieStatus.text = pending == 0 ? "Add a movie title after q= and choose Search. The provider receives your query." : "Waiting for the previous request to finish.";
    }

    public void ResetMovieSearch()
    {
        if (pending != 0) cancelled = true;
        ClearMovies();
        movieQuery.SetUrl(moviePrefix);
        movieStatus.text = pending == 0 ? "Append a title to the address above." : "Cancelled. Waiting for the provider to finish.";
    }

    private bool CanLookup()
    {
        CheckLookupTimeout();
        if (pending != 0) { movieStatus.text = "A request is still pending."; return false; }
        if (Time.time < nextLookup) { movieStatus.text = "Allow five seconds between lookups. Try again shortly."; return false; }
        return true;
    }

    private void Lookup(VRCUrl url, int kind)
    {
        if (kind != 3 && Time.time < providerCooldown)
        { movieStatus.text = "Provider rate limit. Wait one minute before trying again."; return; }
        if (url.Get() == retiredA || url.Get() == retiredB)
        { movieStatus.text = "That exact request is still outstanding. Try another title or use Sources."; return; }
        requesting = url.Get();
        pending = kind;
        cancelled = false;
        timeoutShown = false;
        waitUntil = Time.time + 30f;
        nextLookup = Time.time + 5.25f;
        movieStatus.text = kind == 3 ? "Checking the VRChat package list on GitHub..." : (kind == 1 ? "Searching VRMovie..." : "Checking the selected title...");
        VRCStringDownloader.LoadUrl(url, (IUdonEventReceiver)this);
    }

    // Trusted transport check. It never contains the query and never contacts VRMovie.
    public void CheckConnection()
    {
        if (moviePanel == null || !moviePanel.activeSelf || !CanLookup()) return;
        if (!Utilities.IsValid(controlUrl) || controlUrl.Get() != "https://vrchat.github.io/packages/index.json")
        { movieStatus.text = "Trusted check missing. Rebuild this panel."; return; }
        ClearMovies();
        Lookup(controlUrl,3);
    }

    public void SearchMovies()
    {
        if (moviePanel == null || !moviePanel.activeSelf || !CanLookup()) return;
        VRCUrl url = movieQuery.GetUrl();
        string prefix = "https://vr-m.net/0/s?q=";
        ClearMovies();
        if (!Utilities.IsValid(url) || string.IsNullOrEmpty(url.Get()) || !url.Get().StartsWith(prefix) ||
            url.Get().Length > 256 || url.Get().Length <= prefix.Length)
        { movieStatus.text = "Use Reset, then append a title after q=."; return; }
        string term = url.Get().Substring(prefix.Length).Trim();
        if (term.Length == 0 || term.Contains("&") || term.Contains("#") || term.Contains("\n") || term.Contains("\r"))
        { movieStatus.text = "Enter only a title. Replace & with and."; return; }
        searched = url.Get();
        Lookup(url,1);
    }

    public void MoviesPrevious() { MoveMoviePage(-1); }
    public void MoviesNext() { MoveMoviePage(1); }
    private void MoveMoviePage(int direction)
    {
        if (pending != 0) return;
        // Preserve the original provider index even if an entire page has unusable rows.
        int offset = movieStart + direction * PageSize;
        bool any = false;
        while (offset >= 0 && offset <= lastMovie)
        {
            for (int i = 0; i < PageSize; i++)
                if (!string.IsNullOrEmpty(movieTitles[offset+i])) any = true;
            if (any) break;
            offset += direction * PageSize;
        }
        if (!any) { movieStatus.text = "No more results in that direction."; return; }
        movieStart = offset;
        selectedMovie = -1;
        issuedSlot = -1;
        movieStatus.text = "Select a title to check its availability.";
        DrawMovies();
    }
    public void MovieOne() { SelectMovie(0); }
    public void MovieTwo() { SelectMovie(1); }
    public void MovieThree() { SelectMovie(2); }
    public void MovieFour() { SelectMovie(3); }
    public void MovieFive() { SelectMovie(4); }

    private void SelectMovie(int row)
    {
        int slot = movieStart + row;
        if (pending != 0 || string.IsNullOrEmpty(movieTitles[slot])) return;
        selectedMovie = slot;
        issuedSlot = -1;
        movieStatus.text = "Check title to request a playback link. No change to the room yet.";
        DrawMovies();
    }

    public void ConfirmMovie()
    {
        if (pending != 0) return;
        if (selectedMovie < 0) { movieStatus.text = "Select a search result first."; return; }
        VRCUrl query = movieQuery.GetUrl();
        if (Time.time > validUntil || !Utilities.IsValid(query) || query.Get() != searched)
        { ClearMovies(); movieStatus.text = "Search changed or expired. Search again."; return; }
        if (issuedSlot < 0)
        {
            if (!CanLookup()) return;
            if (movieSelections == null || selectedMovie >= movieSelections.Length)
            { movieStatus.text = "Rebuild the VRMovie menu for 50 results."; return; }
            VRCUrl choice = movieSelections[selectedMovie];
            if (!Utilities.IsValid(choice) || choice.Get() != "https://vr-m.net/0/l/" + selectedMovie.ToString())
            { movieStatus.text = "Selection configuration is missing."; return; }
            Lookup(choice,2);
            return;
        }
        if (moviePlayback == null || issuedSlot >= moviePlayback.Length)
        { movieStatus.text = "Playback table missing. Rebuild the panel."; return; }
        VRCUrl url = moviePlayback[issuedSlot];
        if (!Utilities.IsValid(url) || url.Get() != "https://vr-m.net/p/" + issuedSlot.ToString() + ".m3u8")
        { movieStatus.text = "Playback address mismatch. Rebuild the panel."; return; }
        string error = SubmitToRoom(url);
        if (error != "") { movieStatus.text = error; return; }
        CloseMovies();
        NotifyProvider("VRMovie sent to player");
    }

    // Accept only the provider's returned numeric slot for the current selection.
    // This table is constructed at edit time. No other entries are requested.
    private int NumericSlot(string s)
    {
        if (string.IsNullOrEmpty(s) || s.Length > 4 || (s.Length > 1 && s.StartsWith("0"))) return -1;
        int slot = 0;
        for (int j = 0; j < s.Length; j++)
        {
            int d = "0123456789".IndexOf(s.Substring(j,1));
            if (d < 0 || d > 9 || "0123456789".Substring(d,1) != s.Substring(j,1)) return -1;
            slot = slot * 10 + d;
        }
        return slot;
    }

    private string TitleOf(DataDictionary item)
    {
        DataToken name;
        if (!item.TryGetValue("title", TokenType.String, out name) &&
            !item.TryGetValue("name", TokenType.String, out name)) return "";
        string s = name.String.Trim();
        if (s.Length > 120 || s.Contains("\n") || s.Contains("\r")) return "";
        return s;
    }

    private string YearOf(DataDictionary item)
    {
        DataToken date;
        if (!item.TryGetValue("releaseDate", TokenType.String, out date) || date.String.Length < 4) return "";
        string year = date.String.Substring(0,4);
        if (NumericSlot(year) < 1800) return "";
        return year;
    }

    private void CheckLookupTimeout()
    {
        if (pending == 0 || timeoutShown || Time.time <= waitUntil) return;
        timeoutShown = true;
        cancelled = true;
        if (retiredA == "") retiredA = requesting;
        else if (retiredB == "") retiredB = requesting;
        else
        {
            movieStatus.text = "Several requests are still pending. Use Sources or rejoin.";
            return;
        }
        requesting = "";
        pending = 0;
        ClearMovies();
        movieStatus.text = "Timed out. Try another title or use Sources. Late replies will be ignored.";
    }

    private bool TakeReply(IVRCStringDownload response)
    {
        // Udon gives the URL back without a request ID. Never reuse an outstanding address.
        if (!Utilities.IsValid(response.Url)) return false;
        string address = response.Url.Get();
        if (address != "" && address == retiredA) { retiredA = ""; return false; }
        if (address != "" && address == retiredB) { retiredB = ""; return false; }
        if (pending == 0) return false;
        int kind = pending;
        if (address != requesting) return false;
        pending = 0;
        requesting = "";
        if (cancelled || Time.time > waitUntil || !moviePanel.activeSelf)
        {
            if (moviePanel.activeSelf) movieStatus.text = "Previous response discarded. You can search again.";
            return false;
        }
        if (kind == 3) return true;
        VRCUrl current = movieQuery.GetUrl();
        if (!Utilities.IsValid(current) || current.Get() != searched)
        { ClearMovies(); movieStatus.text = "Query changed. Search again."; return false; }
        return true;
    }

    public override void OnStringLoadError(IVRCStringDownload response)
    {
        int kind = pending;
        if (!TakeReply(response)) return;
        ClearMovies();
        string stageName = kind == 3 ? "Trusted check" : (kind == 1 ? "Search" : "Selection");
        int code = response.ErrorCode;
        string detail = "Check connection, URL permissions and service availability.";
        if (code == 401 || code == 403) detail = "Request refused. This does not identify the reason.";
        if (code == 404) detail = "Address not found. Provider paths may have changed.";
        if (code == 429)
        {
            if (kind != 3) providerCooldown = Time.time + 60f;
            detail = "Rate limited. Stop and try again later.";
        }
        if (code >= 500 && code < 600) detail = "Service error. Try later.";
        movieStatus.text = stageName + " failed (" + code.ToString() + "). " + detail;
    }

    public override void OnStringLoadSuccess(IVRCStringDownload response)
    {
        int kind = pending;
        if (!TakeReply(response)) return;
        ProcessMovieBody(kind, response.Result);
    }

    private void ProcessMovieBody(int kind, string body)
    {
        if (kind == 3)
        {
            movieStatus.text = !string.IsNullOrEmpty(body) && body.Length <= 2097152 && body.Contains("com.vrchat.repos.official")
                ? "Trusted download OK. Search separately to test VRMovie."
                : "Trusted response unexpected. Check connection or SDK index.";
            return;
        }
        string step = kind == 1 ? "Search" : "Selection";
        if (string.IsNullOrEmpty(body) || body.Length > 524288)
        { ClearMovies(); movieStatus.text = step + " returned an empty or oversized response."; return; }
        if (body.Trim().StartsWith("<"))
        { ClearMovies(); movieStatus.text = step + " returned a web page. No scripts or links opened."; return; }
        DataToken root;
        if (!VRCJson.TryDeserializeFromJson(body,out root) || root.TokenType != TokenType.DataDictionary)
        { ClearMovies(); movieStatus.text = step + " returned unexpected data. Expected a JSON object."; return; }
        DataDictionary item = root.DataDictionary;
        DataToken result;
        if (kind == 1)
        {
            if (!item.TryGetValue("results",TokenType.DataList,out result))
            { ClearMovies(); movieStatus.text = "Search JSON had no results list. The response format may have changed."; return; }
            DataList rows = result.DataList;
            for (int i=0; i<Mathf.Min(MovieLimit,rows.Count); i++)
            {
                DataToken entry;
                if (!rows.TryGetValue(i,TokenType.DataDictionary,out entry)) continue;
                string title = TitleOf(entry.DataDictionary);
                if (title.Length == 0) continue;
                movieTitles[i] = title;
                movieYears[i] = YearOf(entry.DataDictionary);
                if (movieCount == 0) movieStart = (i / PageSize) * PageSize;
                lastMovie = i;
                movieCount++;
            }
            validUntil = Time.time + 120f;
            DrawMovies();
            movieStatus.text = movieCount == 0 ? "No compatible movies. Try another title." :
                movieCount.ToString() + " results. Select one and choose Check title.";
            return;
        }
        if (kind != 2 || selectedMovie < 0 || Time.time > validUntil)
        { ClearMovies(); movieStatus.text = "Selection expired. Search again."; return; }
        string returnedTitle = TitleOf(item);
        string year = YearOf(item);
        if (returnedTitle == "")
        { ClearMovies(); movieStatus.text = "Selection did not include a title. Playback cancelled."; return; }
        if (returnedTitle.ToLower() != movieTitles[selectedMovie].ToLower() ||
            (year != "" && movieYears[selectedMovie] != "" && year != movieYears[selectedMovie]))
        { ClearMovies(); movieStatus.text = "The title or year could not be confirmed. Search again."; return; }
        if (!item.TryGetValue("lockId",out result))
        { movieStatus.text = "No playback ID. This result may require a different player."; return; }
        int n = -1;
        if (result.TokenType == TokenType.String) n = NumericSlot(result.String);
        if (result.TokenType == TokenType.Double && result.Double >= 0 && result.Double < 10000 &&
            result.Double == (int)result.Double) n = (int)result.Double;
        if (n < 0 || moviePlayback == null || n >= moviePlayback.Length)
        { movieStatus.text = "Unsupported playback ID. No video sent."; return; }
        issuedSlot = n;
        validUntil = Time.time + 45f;
        DrawMovies();
        movieStatus.text = "Provider returned " + returnedTitle + ". Confirm before sharing with the room.";
    }

    // MediaUI 0.8.0 sends this public callback to its configured UI controller.
    public void OnURLInput()
    {
        if (!acceptMediaUI || mediaInput == null) return;
        VRCUrl incoming = mediaInput.GetUrl();
        string prefix = "https://vrc.nya.llc/v1/url/v/";
        if (!Utilities.IsValid(incoming) || string.IsNullOrEmpty(incoming.Get()) ||
            !incoming.Get().StartsWith(prefix) || NumericSlot(incoming.Get().Substring(prefix.Length)) < 0)
        { NotifyProvider("Unexpected MediaUI source"); return; }
        string error = SubmitToRoom(incoming);
        if (error == "")
        {
            CloseMovies();
            catalogPanel.SetActive(false);
            NotifyProvider("MediaUI sent to player");
        }
        else NotifyProvider(error);
    }

    private string SubmitToRoom(VRCUrl link)
    {
        if (Time.time < nextRequest) return "Wait five seconds and try again.";
        if (mediaInput == null || mediaGraph == null || string.IsNullOrEmpty(submitEvent)) return "SDK link missing.";
        if (!Utilities.IsValid(link) || string.IsNullOrEmpty(link.Get()) || !link.Get().StartsWith("https://")) return "Invalid link.";
        mediaInput.SetUrl(link);
        VRCUrl actual = mediaInput.GetUrl();
        if (!Utilities.IsValid(actual) || actual.Get() != link.Get()) return "URL field rejected the link.";
        nextRequest = Time.time + 5.25f;
        if (playerFeedback != null && playerFeedback != mediaGraph) playerFeedback.SendCustomEvent("ExpectPlayback");
        mediaGraph.SendCustomEvent(submitEvent);
        return "";
    }

    private void Start()
    {
        if (stage == null) { enabled = false; return; }
        homePosition = stage.localPosition;
        homeRotation = stage.localRotation;
        homeScale = stage.localScale;
        if (speakers != null) mutedBefore = new bool[speakers.Length];
        Labels();
    }

    private void Labels()
    {
        if (positionLabel != null) positionLabel.text = summonAt > 0f ? "Look now..." : "Place here";
        if (gestureLabel != null) gestureLabel.text = handsEnabled ? "Hands on" : "Hands off";
        if (muteLabel != null) muteLabel.text = muted ? "Unmute" : "Mute";
    }

    // Leave time to look away from the button. Home cancels a pending placement.
    public void PlaceAfterDelay()
    {
        summonAt = Time.time + 1.6f;
        Labels();
    }

    private void PlaceNow()
    {
        summonAt = 0f;
        Labels();
        VRCPlayerApi viewer = Networking.LocalPlayer;
        if (!Utilities.IsValid(viewer) || stage == null) return;
        VRCPlayerApi.TrackingData head = viewer.GetTrackingData(VRCPlayerApi.TrackingDataType.Head);
        // Retain pitch and roll so the picture can face a viewer lying on their side.
        stage.rotation = head.rotation;
        stage.position = head.position + head.rotation * Vector3.forward * Mathf.Clamp(distance, 1.3f, 4f);
    }

    public void ReturnHome()
    {
        summonAt = 0f;
        scale = 1f;
        if (stage != null)
        {
            stage.localPosition = homePosition;
            stage.localRotation = homeRotation;
            stage.localScale = homeScale;
        }
        Labels();
    }

    private void Resize(float delta)
    {
        scale = Mathf.Clamp(scale + delta, 0.6f, 1.6f);
        if (stage != null) stage.localScale = homeScale * scale;
    }
    public void Smaller() { Resize(-0.1f); }
    public void Larger() { Resize(0.1f); }

    public void ToggleAudio()
    {
        if (speakers == null || mutedBefore == null || speakers.Length == 0) return;
        for (int i = 0; i < speakers.Length; i++)
        {
            AudioSource s = speakers[i];
            if (s == null) continue;
            if (!muted) { mutedBefore[i] = s.mute; s.mute = true; }
            else s.mute = mutedBefore[i];
        }
        muted = !muted;
        Labels();
    }

    public void ToggleHands()
    {
        handsEnabled = !handsEnabled;
        held = false;
        holdTime = 0f;
        Labels();
    }

    private void Update()
    {
        if (clearNoticeAt > 0f && Time.time > clearNoticeAt)
        {
            clearNoticeAt = 0f;
            if (providerNotice != null) providerNotice.text = "";
        }
        if (pending == 0 && movieCount > 0 && Time.time > validUntil)
        {
            ClearMovies();
            movieStatus.text = "Selection expired. Search again.";
        }
        CheckLookupTimeout();
        if (allowKeyboard && Input.GetKeyDown(KeyCode.F8)) PlaceAfterDelay();
        if (summonAt > 0f && Time.time >= summonAt) PlaceNow();
        if (!handsEnabled || Time.time < nextSample) return;
        nextSample = Time.time + 0.1f;
        VRCPlayerApi p = Networking.LocalPlayer;
        if (!Utilities.IsValid(p) || !p.IsUserInVR()) { holdTime = 0f; held = false; return; }
        Vector3 h = p.GetTrackingData(VRCPlayerApi.TrackingDataType.Head).position;
        Vector3 l = p.GetTrackingData(VRCPlayerApi.TrackingDataType.LeftHand).position;
        Vector3 r = p.GetTrackingData(VRCPlayerApi.TrackingDataType.RightHand).position;
        bool raised = l.y > h.y + 0.10f && r.y > h.y + 0.10f && Vector3.Distance(l, r) < 0.35f;
        if (!raised) { holdTime = 0f; held = false; return; }
        if (held) return;
        if (holdTime == 0f) holdTime = Time.time;
        if (Time.time - holdTime >= 1.2f) { held = true; PlaceAfterDelay(); }
    }
}
