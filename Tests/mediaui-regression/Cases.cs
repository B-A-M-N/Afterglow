// Offline runtime regression harness for the patched MediaUI manager.
//
// Compiles the real NyaResultsManager.cs against stand-ins for Unity, the
// VRChat SDK, JSON and the clock, then drives the request handlers directly.
// No provider requests, account calls or video loads.
//
//   dotnet run --project Tests/mediaui-regression/Offline.csproj \
//     -p:ManagerFile=/absolute/path/NyaResultsManager.cs
//
// The first 14 cases are the independent review's scenarios, unchanged.
// The remaining cases cover the scheduling and data edges the review asked
// for: late replies, timeouts, same-URL retries, empty pools, bounds,
// mixed valid/invalid rows and details-only entries.
using System;
using System.Reflection;
using Arti;
using VRC.SDKBase;
using UnityEngine;
using VRC.SDK3.StringLoading;
using Loader = VRC.SDK3.StringLoading.VRCStringDownloader;

class Cases
{
    static int failures, checks;

    static NyaResultsManager New()
    {
        Time.time = 100;
        Loader.Requests = 0;
        Loader.Last = null;
        NyaResult.Updated = 0;
        NyaResult.Observed = null;
        return new NyaResultsManager
        {
            SearchInputField = new VRC.SDK3.Components.VRCUrlInputField(),
            searchResultTemplate = new GameObject(),
            searchResultParent = new Transform(),
            throbber = new GameObject(),
            resultsInfoText = new TMPro.TextMeshProUGUI(),
            urlsArray = new VRCUrlsArray
            {
                vrcurls_pool = new[] { new VRCUrl("https://example.org/0"), new VRCUrl("https://example.org/1") }
            }
        };
    }

    static IVRCStringDownload Reply(string json, VRCUrl url = null) =>
        new IVRCStringDownload { Url = url ?? Loader.Last, Result = json };

    static void Tick(NyaResultsManager m)
    {
        typeof(NyaResultsManager)
            .GetMethod("Update", BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic)
            ?.Invoke(m, null);
    }

    static void Check(string name, Func<NyaResultsManager, bool> run)
    {
        checks++;
        var m = New();
        string err = "";
        bool good = false;
        try { good = run(m); }
        catch (Exception e) { err = " " + e.GetType().Name; }
        if (!good) failures++;
        Console.WriteLine((good ? "PASS " : "FAIL ") + name + err +
            " | requests=" + Loader.Requests +
            " rows=" + NyaResult.Updated +
            " slot=" + (NyaResult.Observed?.Get() ?? "-") +
            " busy=" + m.throbber.activeSelf +
            " status=" + m.resultsInfoText?.text);
    }

    static string Rows(string id) => "{\"results\":[{\"title\":\"Demo\",\"vrcurl\":" + id + "}]}";

    static int Main()
    {
        // ---- the independent review's 14 scenarios -------------------------
        Check("valid integer maps to expected slot", m => { m.Movies(); m.OnStringLoadSuccess(Reply(Rows("1"))); return NyaResult.Observed == m.urlsArray.vrcurls_pool[1]; });
        Check("matching error releases next request", m => { m.Movies(); m.OnStringLoadError(Reply("")); Time.time += 7; m.TV(); return Loader.Requests == 2; });
        Check("unrelated success does not clear active request", m => { m.Movies(); m.OnStringLoadSuccess(Reply(Rows("1"), new VRCUrl("https://example.org/old"))); m.OnStringLoadSuccess(Reply(Rows("0"))); return NyaResult.Observed == m.urlsArray.vrcurls_pool[0]; });
        Check("switching category cannot display movie under TV", m => { m.Movies(); var old = Loader.Last; m.TV(); m.OnStringLoadSuccess(Reply(Rows("1"), old)); return !m.SearchInputField.GetUrl().Get().Contains("/tv/") || NyaResult.Updated == 0; });
        Check("duplicate category click keeps loading state", m => { m.Movies(); m.Movies(); return Loader.Requests == 1 && m.throbber.activeSelf; });
        Check("unrelated error does not cancel active request", m => { m.Movies(); m.OnStringLoadError(Reply("", new VRCUrl("https://example.org/old"))); m.OnStringLoadSuccess(Reply(Rows("1"))); return NyaResult.Updated == 1; });
        Check("no callback permits another category after 3 minutes", m => { m.Movies(); Time.time += 180; Tick(m); m.TV(); return Loader.Requests == 2; });
        Check("fractional ID cannot map to valid slot", m => { m.Movies(); m.OnStringLoadSuccess(Reply(Rows("1.5"))); return NyaResult.Observed == null; });
        Check("negative fractional ID cannot map to slot zero", m => { m.Movies(); m.OnStringLoadSuccess(Reply(Rows("-0.5"))); return NyaResult.Observed == null; });
        Check("missing pool handled", m => { m.urlsArray.vrcurls_pool = null; m.Movies(); m.OnStringLoadSuccess(Reply(Rows("1"))); return NyaResult.Observed == null; });
        Check("array root handled without dictionary access", m => { m.Movies(); m.OnStringLoadSuccess(Reply("[]")); return !m.throbber.activeSelf && NyaResult.Updated == 0; });
        Check("missing status label handled", m => { m.resultsInfoText = null; m.Movies(); return true; });
        Check("missing search field handled", m => { m.SearchInputField = null; m.Anime(); return true; });
        Check("no blank search request", m => { m.TV(); m.OnStringLoadSuccess(Reply("{\"results\":[]}")); Time.time += 7; m.Search(); return Loader.Requests == 1; });

        // ---- scheduling and data edges the review asked for ----------------
        Check("late error after newer request is ignored", m =>
        {
            m.Movies();
            var old = Loader.Last;
            m.TV();
            m.OnStringLoadError(Reply("", old));
            m.OnStringLoadSuccess(Reply(Rows("0")));
            return Loader.Requests == 2 && NyaResult.Updated == 1;
        });

        Check("late success after timeout is ignored", m =>
        {
            m.Movies();
            Time.time += 180;
            Tick(m);
            m.OnStringLoadSuccess(Reply(Rows("1")));
            return NyaResult.Updated == 0 && !m.throbber.activeSelf;
        });

        Check("identical URL is not retried during the guard window", m =>
        {
            m.Movies();
            Time.time += 180;
            Tick(m);
            m.Movies();
            bool blocked = Loader.Requests == 1 && m.resultsInfoText.text.Length > 0;
            Time.time += 31;
            m.Movies();
            return blocked && Loader.Requests == 2;
        });

        Check("empty pool handled", m =>
        {
            m.urlsArray.vrcurls_pool = new VRCUrl[0];
            m.Movies();
            m.OnStringLoadSuccess(Reply(Rows("0")));
            return NyaResult.Observed == null && NyaResult.Updated == 0;
        });

        Check("upper-bound ID handled", m =>
        {
            m.Movies();
            m.OnStringLoadSuccess(Reply(Rows("2")));
            return NyaResult.Observed == null && NyaResult.Updated == 0;
        });

        Check("invalid rows do not displace valid rows", m =>
        {
            m.Movies();
            m.OnStringLoadSuccess(Reply("{\"results\":[{\"title\":\"Bad\",\"vrcurl\":1.5},{\"title\":\"Good\",\"vrcurl\":1}]}"));
            return NyaResult.Updated == 1 && NyaResult.Observed == m.urlsArray.vrcurls_pool[1];
        });

        Check("details-only entry is preserved", m =>
        {
            m.Movies();
            m.OnStringLoadSuccess(Reply("{\"results\":[{\"title\":\"Details only\"}]}"));
            return NyaResult.Updated == 1;
        });

        Check("non-dictionary row is skipped safely", m =>
        {
            m.Movies();
            m.OnStringLoadSuccess(Reply("{\"results\":[42,{\"title\":\"Good\",\"vrcurl\":0}]}"));
            return NyaResult.Updated == 1 && NyaResult.Observed == m.urlsArray.vrcurls_pool[0];
        });

        Check("missing template handled without rows", m =>
        {
            m.searchResultTemplate = null;
            m.Movies();
            m.OnStringLoadSuccess(Reply(Rows("0")));
            return NyaResult.Updated == 0 && m.resultsInfoText.text == "Setup error";
        });

        Check("search with a real query submits once", m =>
        {
            m.TV();
            m.OnStringLoadSuccess(Reply("{\"results\":[]}"));
            Time.time += 7;
            m.SearchInputField.SetUrl(new VRCUrl("https://vrc.nya.llc/v1/tv/search?q=sting"));
            m.Search();
            return Loader.Requests == 2 && Loader.Last.Get().EndsWith("?q=sting");
        });

        // A client may revisit a category before the original download completes.
        // A single coalesced Movies download is fine. If it issued a third request,
        // the first result must not settle the new one.
        Check("Movies TV Movies does not race stale success", m =>
        {
            m.Movies(); var first = Loader.Last;
            Time.time += 6; m.TV(); var tv = Loader.Last;
            Time.time += 6; m.Movies();
            if (Loader.Requests == 2) {
                m.OnStringLoadSuccess(Reply(Rows("0"), tv));
                m.OnStringLoadSuccess(Reply(Rows("1"), first));
                return NyaResult.Updated == 1 && !m.throbber.activeSelf &&
                    NyaResult.Observed == m.urlsArray.vrcurls_pool[1] &&
                    m.SearchInputField.GetUrl().Get().Contains("/mov/");
            }
            var current = Loader.Last;
            m.OnStringLoadSuccess(Reply(Rows("0"), first));
            m.OnStringLoadSuccess(Reply(Rows("1"), current));
            return NyaResult.Updated == 1 && NyaResult.Observed == m.urlsArray.vrcurls_pool[1];
        });
        Check("Movies TV Movies does not race stale error", m =>
        {
            m.Movies(); var first = Loader.Last;
            Time.time += 6; m.TV(); var tv = Loader.Last;
            Time.time += 6; m.Movies();
            if (Loader.Requests == 2) {
                m.OnStringLoadError(Reply("",tv));
                m.OnStringLoadSuccess(Reply(Rows("1"),first));
            } else {
                var current = Loader.Last;
                m.OnStringLoadError(Reply("",first));
                m.OnStringLoadSuccess(Reply(Rows("1"),current));
            }
            return NyaResult.Updated == 1 && NyaResult.Observed == m.urlsArray.vrcurls_pool[1];
        });
        Check("cooldown rejection preserves current TV success", m =>
        {
            m.Movies(); Time.time += 151; Tick(m);
            m.TV(); var tv = Loader.Last;
            Time.time += 6; m.Movies();
            m.OnStringLoadSuccess(Reply(Rows("1"),tv));
            return Loader.Requests == 2 && NyaResult.Updated == 1 &&
                m.SearchInputField.GetUrl().Get().Contains("/tv/") && !m.throbber.activeSelf;
        });
        Check("cooldown rejection preserves current TV error", m =>
        {
            m.Movies(); Time.time += 151; Tick(m);
            m.TV(); var tv = Loader.Last;
            Time.time += 6; m.Movies();
            m.OnStringLoadError(Reply("",tv));
            return Loader.Requests == 2 && !m.throbber.activeSelf &&
                m.SearchInputField.GetUrl().Get().Contains("/tv/") &&
                m.resultsInfoText.text.Contains("Network error");
        });
        Check("whitespace-only search rejected", m =>
        {
            m.TV();m.OnStringLoadSuccess(Reply(Rows("1")));Time.time+=6;
            m.SearchInputField.SetUrl(new VRCUrl("https://vrc.nya.llc/v1/tv/search?q=   "));
            m.Search();return Loader.Requests==1;
        });
        Check("user-edited non-provider address rejected", m =>
        {
            m.SearchInputField.SetUrl(new VRCUrl("https://example.org/search?q=demo"));
            m.Search();return Loader.Requests==0;
        });
        Check("category-specific query required", m =>
        {
            m.TV();m.OnStringLoadSuccess(Reply(Rows("1")));Time.time+=6;
            m.SearchInputField.SetUrl(new VRCUrl("https://vrc.nya.llc/v1/mov/search?q=demo"));
            m.Search();return Loader.Requests==1;
        });
        Check("wrong parameter rejected", m =>
        {
            m.SearchInputField.SetUrl(new VRCUrl("https://vrc.nya.llc/v1/mov/search?input=demo"));
            m.Search();return Loader.Requests==0;
        });
        Check("invalid typed slot is not a details-only entry", m =>
        {
            m.Movies();m.OnStringLoadSuccess(Reply(Rows("\"1\"")));return NyaResult.Updated==0;
        });
        Check("empty playback URL is never bound", m =>
        {
            m.urlsArray.vrcurls_pool[1]=new VRCUrl("");
            m.Movies();m.OnStringLoadSuccess(Reply(Rows("1")));return NyaResult.Updated==0;
        });

        Check("adopting a pending category keeps the original deadline", m =>
        {
            m.Movies(); Time.time+=100; m.TV(); Time.time+=40; m.Movies();
            Time.time+=11;Tick(m);
            return Loader.Requests==2 && !m.throbber.activeSelf && m.resultsInfoText.text.Contains("timed out");
        });
        Check("late detached reply is drained without replacing visible rows", m =>
        {
            m.Movies();var first=Loader.Last;Time.time+=6;m.TV();var tv=Loader.Last;
            m.OnStringLoadSuccess(Reply(Rows("0"),first));
            m.OnStringLoadSuccess(Reply(Rows("1"),tv));
            if (NyaResult.Updated!=1 || NyaResult.Observed!=m.urlsArray.vrcurls_pool[1]) return false;
            Time.time+=6;m.Movies();
            return Loader.Requests==3 && m.throbber.activeSelf;
        });
        Check("saturated request table preserves active search and recovers", m =>
        {
            var first=new VRCUrl("https://vrc.nya.llc/v1/mov/search?q=Title0");
            for (int i=0;i<13;i++){
                Time.time+=6;
                m.SearchInputField.SetUrl(new VRCUrl("https://vrc.nya.llc/v1/mov/search?q=Title"+i));
                m.Search();
            }
            if(Loader.Requests!=12 || !m.throbber.activeSelf || !Loader.Last.Get().EndsWith("Title11"))return false;
            m.OnStringLoadError(Reply("",first));
            m.OnStringLoadSuccess(Reply(Rows("1")));
            if (NyaResult.Updated!=1 || m.throbber.activeSelf)return false;
            m.SearchInputField.SetUrl(new VRCUrl("https://vrc.nya.llc/v1/mov/search?q=Title12"));
            m.Search();return Loader.Requests==13;
        });
        Check("query reselected after switching away adopts original request", m =>
        {
            var key=new VRCUrl("https://vrc.nya.llc/v1/mov/search?q=Title");
            m.SearchInputField.SetUrl(key);m.Search();Time.time+=6;
            m.SearchInputField.SetUrl(new VRCUrl("https://vrc.nya.llc/v1/mov/search?q=Other"));m.Search();
            var other=Loader.Last;Time.time+=6;
            m.SearchInputField.SetUrl(key);m.Search();
            m.OnStringLoadError(Reply("",other));m.OnStringLoadSuccess(Reply(Rows("1"),key));
            return Loader.Requests==2 && NyaResult.Updated==1 && NyaResult.Observed==m.urlsArray.vrcurls_pool[1];
        });

        Console.WriteLine(checks + " scenarios, " + failures + " failed");
        return failures == 0 ? 0 : 1;
    }
}
