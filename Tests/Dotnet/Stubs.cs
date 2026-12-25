// Narrow doubles for running the real Afterglow sources as C# outside Unity.
// None of these types are for use in a Unity project. No network access.
using System;
using VRC.SDKBase;

namespace UnityEngine {
 public class HideInInspector : Attribute {}
 public class RangeAttribute : Attribute { public RangeAttribute(float a,float b){} }
 public class GameObject {
    public bool activeSelf=true;
    public Transform transform=new Transform();
    public void SetActive(bool b)=>activeSelf=b;
 }
 public class AudioSource { public bool mute; public float volume=1f; }
 public class Sprite {}
 public class CanvasGroup { public float alpha=1f; }
 public struct Color {
    public float r,g,b,a;
    public Color(float r,float g,float b,float a){this.r=r;this.g=g;this.b=b;this.a=a;}
 }
 public struct Color32 {
    public byte r,g,b,a;
    public Color32(byte r,byte g,byte b,byte a){this.r=r;this.g=g;this.b=b;this.a=a;}
    public static implicit operator Color(Color32 c)=>new Color(c.r/255f,c.g/255f,c.b/255f,c.a/255f);
 }
 public class Transform {
    public GameObject gameObject { get { return _go ?? (_go = new GameObject()); } }
    private GameObject _go;
    public Transform parent;
    public Vector3 position,localPosition,localScale; public Quaternion rotation,localRotation;
 }
 public struct Vector3 {
    public float x,y,z; public static Vector3 forward=>default; public static Vector3 one=>new Vector3{x=1,y=1,z=1};
    public static float Distance(Vector3 a,Vector3 b)=>0;
    public static Vector3 operator +(Vector3 a,Vector3 b)=>default;
    public static Vector3 operator -(Vector3 a,Vector3 b)=>default;
    public static Vector3 operator *(Vector3 a,float b)=>new Vector3{x=a.x*b,y=a.y*b,z=a.z*b};
 }
 public struct Quaternion {public static Vector3 operator *(Quaternion a,Vector3 b)=>default;}
 public static class Mathf {
    public static int Min(int a,int b)=>Math.Min(a,b);
    public static float Clamp(float a,float lo,float hi)=>Math.Clamp(a,lo,hi);
    public static float Clamp01(float a)=>Math.Clamp(a,0f,1f);
    public static float Lerp(float a,float b,float t)=>a+(b-a)*Clamp01(t);
    public static int CeilToInt(float a)=> (int)Math.Ceiling(a);
    public static int FloorToInt(float a)=> (int)Math.Floor(a);
 }
 public static class Time { public static float time=100; public static float deltaTime=0.05f; }
 public enum KeyCode {F8}
 public static class Input {public static bool GetKeyDown(KeyCode k)=>false;}
}
namespace UnityEngine.UI {
 public class Text {public string text=""; public Transform transform=new Transform{parent=new Transform()};}
 public class InputField {public string text="";}
 public class Image {public Sprite sprite; public Color color;}
 public class Slider {public GameObject gameObject=new GameObject(); public float value; public bool interactable=true;}
}
namespace TMPro {
 public class TextMeshProUGUI {public string text=""; public UnityEngine.Color color; public UnityEngine.Transform transform=new UnityEngine.Transform{parent=new UnityEngine.Transform()};}
}
namespace UdonSharp {
 public enum BehaviourSyncMode {None,Manual}
 public class UdonBehaviourSyncModeAttribute : Attribute {public UdonBehaviourSyncModeAttribute(BehaviourSyncMode m){}}
 public class UdonSyncedAttribute : Attribute {}
 public class UdonSharpBehaviour {
   public bool enabled=true;
   public UnityEngine.GameObject gameObject=new UnityEngine.GameObject();
   public int Serializations;
   public void RequestSerialization(){Serializations++;}
   public virtual void OnVideoStart() {}
   public virtual void OnVideoReady() {}
   public virtual void OnVideoEnd() {}
   public virtual void OnVideoError(VRC.SDK3.Components.Video.VideoError e) {}
   public virtual void OnDeserialization() {}
   public virtual void OnPlayerLeft(VRC.SDKBase.VRCPlayerApi p) {}
   public virtual void OnOwnershipTransferred(VRC.SDKBase.VRCPlayerApi p) {}
 }
}
namespace VRC.SDKBase {
 public class VRCUrl {
   readonly string value;
   public static readonly VRCUrl Empty=new VRCUrl("");
   public VRCUrl(string s){value=s;}
   public string Get()=>value;
 }
 public static class Utilities {public static bool IsValid(object o)=>o!=null;}
 public static class Networking {
    public static VRCPlayerApi InstanceOwner=new VRCPlayerApi{playerId=1};
    public static bool IsMaster=true;
    public static bool LocalPlayerValid=true;
    public static int OwnerPlayerId=1;      // -1 means nobody owns the object
    public static int LocalPlayerId=1;
    public static double ServerTime=1000.0;
    public static bool IsInstanceOwner=>LocalPlayerValid && InstanceOwner!=null && InstanceOwner.playerId==LocalPlayerId;
    public static bool IsOwner(UnityEngine.GameObject o)=>OwnerPlayerId==LocalPlayerId;
    public static void SetOwner(VRCPlayerApi p,UnityEngine.GameObject o){OwnerPlayerId=p.playerId;}
    public static VRCPlayerApi GetOwner(UnityEngine.GameObject o)=>
        OwnerPlayerId<0?null:new VRCPlayerApi{playerId=OwnerPlayerId};
    public static VRCPlayerApi LocalPlayer=>
        LocalPlayerValid?new VRCPlayerApi{playerId=LocalPlayerId}:null;
    public static double GetServerTimeInSeconds()=>ServerTime;
    // The real SDK converts between clock domains. The double keeps the
    // arithmetic so a test can state the elapsed time directly.
    public static double CalculateServerDeltaTime(double now,double previous)=>now-previous;
 }
 public class VRCPlayerApi {
    public int playerId=1;
    public enum TrackingDataType {Head,LeftHand,RightHand}
    public struct TrackingData {public UnityEngine.Vector3 position; public UnityEngine.Quaternion rotation;}
    public TrackingData GetTrackingData(TrackingDataType t)=>default;
    public bool IsUserInVR()=>false;
 }
}
namespace VRC.SDK3.Components {
 public class VRCUrlInputField {VRCUrl value; public VRCUrl GetUrl()=>value;public void SetUrl(VRCUrl v){value=v;}}
}
namespace VRC.SDK3.Video.Components.Base {
 public class BaseVRCVideoPlayer {
   public int Plays; public int Stops; public int Seeks; public string LastUrl=""; public float LastTime=-1;
   public bool IsPlaying; public bool IsReady;
   public float Duration=0f; public float Position=0f;
   public void PlayURL(VRC.SDKBase.VRCUrl u){Plays++;LastUrl=u.Get();LastTime=-1;IsPlaying=true;IsReady=true;}
   public void SetTime(float t){Seeks++;LastTime=t;Position=t;}
   public int Pauses; public int Resumes;
   public void Pause(){Pauses++;IsPlaying=false;}
   public void Play(){Resumes++;IsPlaying=true;}
   public void Stop(){Stops++;IsPlaying=false;IsReady=false;}
   public float GetDuration()=>Duration;
   public float GetTime()=>Position;
 }
}
namespace VRC.Udon {
 public class UdonBehaviour {
   public int Sends; public string Last;
   public void SendCustomEvent(string evt){Last=evt; Sends++;}
 }
}
namespace VRC.SDK3.Components.Video {
 public enum VideoError {Unknown,InvalidURL,AccessDenied,PlayerError,RateLimited}
}