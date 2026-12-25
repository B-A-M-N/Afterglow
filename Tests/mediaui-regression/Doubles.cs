using System;
using System.Linq;
using System.Text.Json;
using VRC.SDKBase;
using VRC.SDK3.StringLoading;
using VRC.SDK3.Data;
using VRC.Udon.Common.Interfaces;
using UnityEngine;

namespace UnityEngine {
 public class GameObject {
  public bool activeSelf;
  public void SetActive(bool b)=>activeSelf=b;
  public T GetComponent<T>() where T:new()=>new T();
 }
 public class Transform {}
 public static class Time {public static float time; public static float realtimeSinceStartup=>time;}
 public static class Debug {public static void Log(object v){} public static void LogError(object v){}}
}
namespace UnityEngine.UI {public class Scrollbar {public float value;}}
namespace TMPro {public class TextMeshProUGUI {public string text="";}}
namespace VRC.Udon.Common.Interfaces {public interface IUdonEventReceiver {}}
namespace UdonSharp {
 public class UdonSharpBehaviour : IUdonEventReceiver {
  public bool enabled=true;
  public GameObject Instantiate(GameObject t,Transform p)=>new GameObject();
  public void Destroy(GameObject g){}
  public virtual void OnStringLoadSuccess(IVRCStringDownload r){}
  public virtual void OnStringLoadError(IVRCStringDownload r){}
 }
}
namespace VRC.SDKBase {
 public class VRCUrl {readonly string value; public VRCUrl(string s){value=s;} public string Get()=>value;}
 public static class Utilities {public static bool IsValid(object o)=>o!=null;}
}
namespace VRC.SDK3.Components {
 public class VRCUrlInputField {VRCUrl value; public VRCUrl GetUrl()=>value;public void SetUrl(VRCUrl v){value=v;}}
}
namespace VRC.Udon {public class UdonBehaviour {}}
namespace VRC.SDK3.StringLoading {
 public class IVRCStringDownload {public VRCUrl Url; public string Result; public int ErrorCode;public string Error="test";}
 public static class VRCStringDownloader {
  public static int Requests; public static VRCUrl Last;
  public static void LoadUrl(VRCUrl url,IUdonEventReceiver target){Last=url; Requests++;}
 }
}
namespace VRC.SDK3.Data {
 public enum TokenType {Other,String,Double,DataList,DataDictionary}
 public struct DataToken {
  readonly JsonElement e;
  public DataToken(JsonElement value){e=value;}
  public TokenType TokenType=>e.ValueKind switch{
   JsonValueKind.Object=>TokenType.DataDictionary, JsonValueKind.Array=>TokenType.DataList,
   JsonValueKind.String=>TokenType.String,JsonValueKind.Number=>TokenType.Double,_=>TokenType.Other};
  public DataDictionary DataDictionary=>new DataDictionary(e);
  public DataList DataList=>new DataList(e);
  public string String=>e.GetString(); public double Double=>e.GetDouble();
 }
 public class DataDictionary {
  readonly JsonElement e; public DataDictionary(JsonElement value){e=value;}
  public bool TryGetValue(string k,out DataToken v){
   bool b=e.TryGetProperty(k,out var item);v=new DataToken(item);return b;
  }
  public bool TryGetValue(string k,TokenType type,out DataToken v)=>TryGetValue(k,out v)&&v.TokenType==type;
 }
 public class DataList {
  readonly JsonElement e; public DataList(JsonElement value){e=value;}
  public int Count=>e.GetArrayLength();
  public DataToken[] ToArray()=>e.EnumerateArray().Select(x=>new DataToken(x)).ToArray();
 }
 public static class VRCJson {
  public static bool TryDeserializeFromJson(string s,out DataToken token){
   try {using var doc=JsonDocument.Parse(s);token=new DataToken(doc.RootElement.Clone());return true;}
   catch(JsonException){token=default;return false;}
  }
 }
}
namespace Arti {
 public class DetailsManager {}
 public class VRCUrlsArray {public VRCUrl[] vrcurls_pool;}
 public class NyaResult {
  public VRCUrl url;
  public VRC.Udon.UdonBehaviour UiController;
  public VRC.SDK3.Components.VRCUrlInputField UrlInputField;
  public NyaResultsManager ResultsManager;
  public static int Updated; public static VRCUrl Observed;
  public void UpdateDataToken(DataToken t){ Updated++;Observed=url; }
 }
 public static class TestArrays {
  public static T[] Resize<T>(this T[] a,int n){Array.Resize(ref a,n);return a;}
  public static T[] Add<T>(this T[] a,T x)=>a.Append(x).ToArray();
 }
}
