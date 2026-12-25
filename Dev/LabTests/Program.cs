// Compile alongside the original world source. No production code changes or sockets required.
using System;
using System.IO;
using System.Reflection;
using VRC.SDK3.Components.Video;
using System.Linq;
using System.Text.Json;
using UnityEngine;
using UnityEngine.UI;
using VRC.SDKBase;
using VRC.SDK3.Components;
using VRC.SDK3.StringLoading;
using VRC.Udon;
using Loader=VRC.SDK3.StringLoading.VRCStringDownloader;

class Program {
 static readonly string host="https://vr-m.net/";
 static readonly AfterglowView v=new AfterglowView{
    moviePanel=new GameObject(),catalogPanel=new GameObject(),movieQuery=new VRCUrlInputField(),
    movieStatus=new Text(),moviePage=new Text(),moviePlayLabel=new Text(),providerNotice=new Text(),
    movieRows=Enumerable.Range(0,5).Select(i=>new Text()).ToArray(),
    moviePrefix=new VRCUrl(host+"0/s?q="),controlUrl=new VRCUrl("https://vrchat.github.io/packages/index.json"),
    movieSelections=Enumerable.Range(0,50).Select(i=>new VRCUrl(host+"0/l/"+i)).ToArray(),
    moviePlayback=Enumerable.Range(0,10000).Select(i=>new VRCUrl(host+"p/"+i+".m3u8")).ToArray(),
    mediaInput=new VRCUrlInputField(),mediaGraph=new UdonBehaviour(),submitEvent="OnURLChanged"
 };
 static int checks;
 static void Check(bool pass,string name){
    if(!pass)throw new Exception(name+" at check "+checks+" ("+v.movieStatus.text+")");checks++;
 }
 static void StartSearch(){
    if(!v.moviePanel.activeSelf)v.ToggleMovies();
    Time.time+=6;
    v.movieQuery.SetUrl(new VRCUrl(host+"0/s?q=Offline+example"));
    int before=Loader.Requests; v.SearchMovies();
    Check(Loader.Requests==before+1&&Loader.Last.Get()==v.movieQuery.GetUrl().Get(),"search");
 }
 static void Reply(string data,int status=200){
    var reply=new IVRCStringDownload{Url=Loader.Last,Result=data,ErrorCode=status};
    if(status==200)v.OnStringLoadSuccess(reply);else v.OnStringLoadError(reply);
 }
 static void Choose(int n){
    for(int i=0;i<n/5;i++)v.MoviesNext();
    new Action[]{v.MovieOne,v.MovieTwo,v.MovieThree,v.MovieFour,v.MovieFive}[n%5]();
    Time.time+=6;v.ConfirmMovie();
    Check(Loader.Last.Get()==host+"0/l/"+n,"wrong selection");
 }
 static string Read(string path){
    if(new FileInfo(path).Length>2097152)throw new Exception("Input exceeds 2 MiB.");
    return File.ReadAllText(path);
 }
 static int Main(string[] args){
    v.ToggleMovies();
    if(args.Length==2 && (args[0]=="--search"||args[0]=="--control")){
        if(args[0]=="--control")v.CheckConnection();else StartSearch();
        Reply(Read(args[1]));
        Console.WriteLine("Offline response replay | "+v.movieStatus.text);
        return 0;
    }
    if(args.Length!=0){Console.WriteLine("Use no arguments for tests or --search FILE or --control FILE for local response replay.");return 2;}
    v.sourceNames=Enumerable.Range(1,6).Select(i=>"Source "+i).ToArray();
    v.sourceUrls=Enumerable.Range(1,6).Select(i=>new VRCUrl("https://example.org/"+i)).ToArray();
    v.sourceRows=Enumerable.Range(0,4).Select(i=>new Text()).ToArray();
    v.sourcePage=new Text();v.sourceStatus=new Text();v.sourceFilter=new InputField();
    v.FilterSources();v.ChooseThird();
    Check(v.sourceRows[2].text.StartsWith(">  3")&&v.sourceStatus.text.Contains("example.org"),"preview host");
    v.ChooseFirst();
    Check(!v.sourceRows[2].text.StartsWith(">")&&v.sourceRows[0].text.StartsWith(">"),"one selection");
    v.SourcesNext();
    Check(v.sourceRows[0].text.StartsWith("5")&&v.sourceRows[2].text=="","page reset");
    v.sourceFilter.text="source 6";v.FilterSources();
    Check(v.sourceRows[0].text.EndsWith("Source 6")&&v.sourceRows[1].text=="","filter");
    Check(v.mediaGraph.Sends==0&&Loader.Requests==0,"local browsing");
    v.CheckConnection();Check(Loader.Last.Get()==v.controlUrl.Get(),"trusted control");
    Reply("{\"id\":\"com.vrchat.repos.official\"}");Check(v.movieStatus.text.Contains("OK"),"control response");
    string rows=JsonSerializer.Serialize(new{results=Enumerable.Range(0,53).Select(i=>new {title="Film "+i,releaseDate="2020"})});
    for(int i=0;i<50;i++){
        int before=Loader.Requests;
        StartSearch();Reply(rows);Check(v.movieStatus.text.StartsWith("50 results"),"cap");
        Choose(i);Check(Loader.Requests==before+2,"bulk request");
        Check(v.moviePage.text==(i/5+1)+" / 10","page");
        Reply(JsonSerializer.Serialize(new {title="Film "+i,releaseDate="2020",lockId=9999-i}));
        Check(v.mediaGraph.Sends==i&&v.moviePlayLabel.text=="Play for room","unconfirmed playback");
        v.ConfirmMovie();v.ConfirmMovie();
        Check(v.mediaGraph.Sends==i+1&&v.mediaGraph.Last=="OnURLChanged"&&v.mediaInput.GetUrl().Get()==host+"p/"+(9999-i)+".m3u8","handoff");
    }
    foreach(int code in new[]{0,401,403,404,429,503}){
        StartSearch();Reply("",code);Check(v.movieStatus.text.Contains("Search failed ("+code+")"),"search error");
        if(code==429){
          Time.time+=7;int before=Loader.Requests;v.SearchMovies();Check(Loader.Requests==before,"429 blocked retry");
          v.CheckConnection();Check(Loader.Last.Get()==v.controlUrl.Get(),"control independent of restriction");
          Reply("{\"id\":\"com.vrchat.repos.official\"}");Time.time+=60;
        }
        StartSearch();Reply(rows);Choose(1);Reply("",code);Check(v.movieStatus.text.Contains("Selection failed ("+code+")"),"selection error");if(code==429)Time.time+=60;
    }
    foreach(string bad in new[]{"","<html><script>throw 1</script>","[]","{}","null","no",new string('x',524289)}){
        StartSearch();Reply(bad);Check(v.moviePage.text=="No results","malformed response");
    }
    foreach(string bad in new[]{"{\"lockId\":7}","{\"name\":\"Other\",\"lockId\":0}","{\"name\":\"Film 0\",\"lockId\":-1}","{\"name\":\"Film 0\",\"lockId\":10000}","{\"name\":\"Film 0\",\"lockId\":\"1/2\"}"}){
        StartSearch();Reply(rows);Choose(0);Reply(bad);Check(v.moviePlayLabel.text=="Check title","bad selection");
    }
    StartSearch();Reply(rows);Choose(0);v.ResetMovieSearch();Reply("{\"name\":\"Film 0\",\"lockId\":1}");
    Check(v.moviePage.text=="No results","cancellation");
    StartSearch();Time.time+=31;Reply(rows);Check(v.moviePage.text=="No results","late response");
    StartSearch();Reply(rows);Choose(0);Reply("{\"name\":\"Film 0\",\"lockId\":1}");Time.time+=46;v.ConfirmMovie();
    Check(v.mediaGraph.Sends==50,"expired confirmation");
    // A panel whose playback table failed to serialize must report, not throw.
    var savedPlayback=v.moviePlayback;
    StartSearch();Reply(rows);Choose(0);
    Reply(JsonSerializer.Serialize(new {title="Film 0",releaseDate="2020",lockId=5}));
    v.moviePlayback=null;v.ConfirmMovie();
    Check(v.movieStatus.text.Contains("Playback table missing"),"missing playback table");
    v.moviePlayback=savedPlayback;
    v.acceptMediaUI=true;
    v.mediaInput.SetUrl(new VRCUrl("https://vrc.nya.llc.example/v1/url/v/7"));v.OnURLInput();
    Check(v.mediaGraph.Sends==50,"foreign host");
    v.mediaInput.SetUrl(new VRCUrl("https://vrc.nya.llc/v1/url/v/7"));v.OnURLInput();v.OnURLInput();
    Check(v.mediaGraph.Sends==51,"MediaUI cooldown");
    var update=typeof(AfterglowView).GetMethod("Update",BindingFlags.NonPublic|BindingFlags.Instance);
    StartSearch();var old=Loader.Last;Time.time+=31;update.Invoke(v,null);
    Check(v.movieStatus.text.Contains("Timed out"),"timeout feedback");
    int sent=Loader.Requests;v.SearchMovies();Check(sent==Loader.Requests,"do not reuse outstanding address");
    v.movieQuery.SetUrl(new VRCUrl(host+"0/s?q=Another"));v.SearchMovies();
    Check(Loader.Requests==sent+1,"other search after timeout");
    v.OnStringLoadError(new IVRCStringDownload{Url=old,ErrorCode=403});
    Reply(rows);Check(v.movieStatus.text.StartsWith("50 results"),"late error ignored");
    v.playerFeedback=new UdonBehaviour();
    Choose(0);Reply("{\"title\":\"Film 0\",\"lockId\":1}");v.ConfirmMovie();
    Check(v.playerFeedback.Last=="ExpectPlayback"&&v.mediaGraph.Sends==52,"watcher notified");
    var observer=new AfterglowPlayback{status=new Text()};
    var tick=typeof(AfterglowPlayback).GetMethod("Update",BindingFlags.NonPublic|BindingFlags.Instance);
    observer.ExpectPlayback(); Check(observer.status.text.Contains("Waiting"),"submitted");
    observer.OnVideoReady(); Check(observer.status.text.Contains("ready"),"ready");
    Time.time+=31;tick.Invoke(observer,null); Check(observer.status.text.Contains("No local start"),"missing start");
    observer.OnVideoStart(); Check(observer.status.text.Contains("started"),"start");
    foreach(var pair in new[]{(VideoError.PlayerError,"Player error"),(VideoError.InvalidURL,"Invalid"),(VideoError.AccessDenied,"denied"),(VideoError.RateLimited,"rate limit"),(VideoError.Unknown,"Unknown")}){
        observer.ExpectPlayback();observer.OnVideoError(pair.Item1);
        Check(observer.status.text.Contains(pair.Item2),"playback error "+pair.Item1);
        Time.time+=33;tick.Invoke(observer,null); Check(observer.status.text=="","error cleared");
    }
    Console.WriteLine("PASS "+checks+" C# assertions | 50 choices, control, errors, identity checks, expiry and MediaUI | offline");
    return 0;
 }
}
