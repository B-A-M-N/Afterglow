// Narrow doubles for running the real AfterglowView.cs as C# outside Unity.
// None of these types are for use in a Unity project. No external requests.
using System;
using System.Text.Json;
using VRC.SDKBase;
using VRC.SDK3.StringLoading;
using VRC.Udon.Common.Interfaces;

namespace UnityEngine {
 public class HideInInspector : Attribute {}
 public class RangeAttribute : Attribute { public RangeAttribute(float a,float b){} }
 public class GameObject { public bool activeSelf; public void SetActive(bool b)=>activeSelf=b; }
 public class AudioSource { public bool mute; }
 public class Transform {
    public readonly GameObject gameObject=new GameObject(); public Transform parent;
    public Vector3 position,localPosition,localScale; public Quaternion rotation,localRotation;
 }
 public struct Vector3 {
    public float y; public static Vector3 forward=>default;
    public static float Distance(Vector3 a,Vector3 b)=>0;
    public static Vector3 operator +(Vector3 a,Vector3 b)=>default;
    public static Vector3 operator *(Vector3 a,float b)=>default;
 }
 public struct Quaternion {public static Vector3 operator *(Quaternion a,Vector3 b)=>default;}
 public static class Mathf {
    public static int Min(int a,int b)=>Math.Min(a,b);
    public static float Clamp(float a,float lo,float hi)=>Math.Clamp(a,lo,hi);
 }
 public static class Time { public static float time=100; }
 public enum KeyCode {F8}
 public static class Input {public static bool GetKeyDown(KeyCode k)=>false;}
}
namespace UnityEngine.UI {
 public class Text {public string text=""; public Transform transform=new Transform{parent=new Transform()};}
 public class InputField {public string text="";}
}
namespace VRC.Udon.Common.Interfaces { public interface IUdonEventReceiver {} }
namespace UdonSharp {
 public enum BehaviourSyncMode {None}
 public class UdonBehaviourSyncModeAttribute : Attribute {public UdonBehaviourSyncModeAttribute(BehaviourSyncMode m){}}
 public class UdonSharpBehaviour : IUdonEventReceiver {
   public bool enabled=true;
   public virtual void OnVideoStart() {}
   public virtual void OnVideoReady() {}
   public virtual void OnVideoError(VRC.SDK3.Components.Video.VideoError e) {}
   public virtual void OnStringLoadSuccess(IVRCStringDownload r){}
   public virtual void OnStringLoadError(IVRCStringDownload r){}
 }
}
namespace VRC.SDKBase {
 public class VRCUrl {readonly string value; public VRCUrl(string s){value=s;} public string Get()=>value;}
 public static class Utilities {public static bool IsValid(object o)=>o!=null;}
 public static class Networking {public static VRCPlayerApi LocalPlayer=>null;}
 public class VRCPlayerApi {
    public enum TrackingDataType {Head,LeftHand,RightHand}
    public struct TrackingData {public UnityEngine.Vector3 position; public UnityEngine.Quaternion rotation;}
    public TrackingData GetTrackingData(TrackingDataType t)=>default; public bool IsUserInVR()=>false;
 }
}
namespace VRC.SDK3.Components {
 public class VRCUrlInputField {VRCUrl value; public VRCUrl GetUrl()=>value;public void SetUrl(VRCUrl v){value=v;}}
}
namespace VRC.Udon {
 public class UdonBehaviour {
   public int Sends; public string Last;
   public void SendCustomEvent(string evt){Last=evt; Sends++;}
 }
}
namespace VRC.SDK3.StringLoading {
 public class IVRCStringDownload {public VRCUrl Url; public string Result; public int ErrorCode;}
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
     JsonValueKind.Object=>TokenType.DataDictionary,JsonValueKind.Array=>TokenType.DataList,
     JsonValueKind.String=>TokenType.String,JsonValueKind.Number=>TokenType.Double,_=>TokenType.Other};
   public DataDictionary DataDictionary=>new DataDictionary(e);
   public DataList DataList=>new DataList(e);
   public string String=>e.GetString(); public double Double=>e.GetDouble();
 }
 public class DataDictionary {
   readonly JsonElement e;
   public DataDictionary(JsonElement value){e=value;}
   public bool TryGetValue(string k,out DataToken v){
     bool b=e.TryGetProperty(k,out var item);v=new DataToken(item);return b;
   }
   public bool TryGetValue(string k,TokenType type,out DataToken v)=>TryGetValue(k,out v)&&v.TokenType==type;
 }
 public class DataList {
   readonly JsonElement e; public DataList(JsonElement value){e=value;}
   public int Count=>e.GetArrayLength();
   public bool TryGetValue(int i,TokenType type,out DataToken v){
     v=default; if(i<0||i>=Count)return false;v=new DataToken(e[i]);return v.TokenType==type;
   }
 }
 public static class VRCJson {
   public static bool TryDeserializeFromJson(string s,out DataToken token){
     try {using var doc=JsonDocument.Parse(s);token=new DataToken(doc.RootElement.Clone());return true;}
     catch(JsonException){token=default;return false;}
   }
 }
}

namespace VRC.SDK3.Components.Video {
 public enum VideoError {Unknown,InvalidURL,AccessDenied,PlayerError,RateLimited}
}
