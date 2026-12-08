// Minimal host-side UnityEngine / UI substitutes so `dotnet run` exercises real ProjectEclipse
// UNITY_PS5 production C# files directly without a running Unity player.
using System;
using System.Collections.Generic;
using System.Reflection;
using System.Text.Json;

namespace UnityEngine
{
    public class SerializeField : Attribute { }
    public class AddComponentMenu : Attribute { public AddComponentMenu(string value) { } }
    public class Sprite : Object { }
    public class DefaultExecutionOrder : Attribute { public DefaultExecutionOrder(int value) { } }
    public enum RuntimeInitializeLoadType { SubsystemRegistration, BeforeSceneLoad, AfterSceneLoad, AfterAssembliesLoaded }
    public class RuntimeInitializeOnLoadMethod : Attribute { public RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType value) { } }

    public class Object
    {
        public string name;
        public static void DontDestroyOnLoad(Object value) { }
    }

    public class Component : Object
    {
        public GameObject gameObject;
        public Transform transform => gameObject.transform;
        public T GetComponent<T>() where T : Component => gameObject.GetComponent<T>();
        public void GetComponentsInChildren<T>(bool inactive, List<T> found) where T : Component => gameObject.Collect(inactive, found);
    }

    public class MonoBehaviour : Component
    {
        public bool enabled = true;
        public bool isActiveAndEnabled => enabled && gameObject.activeInHierarchy;
    }

    public class Transform : Component
    {
        public Vector3 position;
        public Transform parent;
        public readonly List<Transform> children = new List<Transform>();
        public void SetParent(Transform value, bool worldPositionStays = false)
        {
            parent?.children.Remove(this);
            parent = value;
            parent?.children.Add(this);
        }
        public bool IsChildOf(Transform value) => this == value || (parent != null && parent.IsChildOf(value));
        public Vector3 TransformPoint(Vector2 point) => position + new Vector3(point.x, point.y, 0);
    }

    public class RectTransform : Transform { public Rect rect; }
    public struct Rect { public Vector2 center; }
    public struct Vector2 { public float x, y; public Vector2(float x, float y) { this.x = x; this.y = y; } }
    public struct Vector3
    {
        public float x, y, z;
        public Vector3(float x, float y, float z) { this.x = x; this.y = y; this.z = z; }
        public static Vector3 up => new Vector3(0, 1, 0);
        public static Vector3 down => new Vector3(0, -1, 0);
        public static Vector3 left => new Vector3(-1, 0, 0);
        public static Vector3 right => new Vector3(1, 0, 0);
        public float sqrMagnitude => x * x + y * y + z * z;
        public static Vector3 operator +(Vector3 a, Vector3 b) => new Vector3(a.x + b.x, a.y + b.y, a.z + b.z);
        public static Vector3 operator -(Vector3 a, Vector3 b) => new Vector3(a.x - b.x, a.y - b.y, a.z - b.z);
        public static float Dot(Vector3 a, Vector3 b) => a.x * b.x + a.y * b.y + a.z * b.z;
    }

    public struct Color { public float r, g, b, a; public Color(float r, float g, float b, float a) { this.r = r; this.g = g; this.b = b; this.a = a; } }

    public static class Mathf
    {
        public static float Max(float a, float b) => Math.Max(a, b);
        public static int Clamp(int value, int low, int high) => Math.Clamp(value, low, high);
        public static float Clamp(float value, float low, float high) => Math.Clamp(value, low, high);
        public static int RoundToInt(float value) => (int)Math.Round(value);
    }

    public sealed class GameObject : Object
    {
        private readonly List<Component> components = new List<Component>();
        public readonly RectTransform transform;
        public bool activeSelf = true;
        public bool activeInHierarchy => activeSelf && (transform.parent == null || transform.parent.gameObject.activeInHierarchy);
        public GameObject(string name = "")
        {
            this.name = name;
            transform = new RectTransform { gameObject = this };
            components.Add(transform);
        }
        public T GetComponent<T>() where T : Component
        {
            foreach (var c in components) if (c is T t) return t;
            return null;
        }
        public T AddComponent<T>() where T : Component, new()
        {
            var c = new T { gameObject = this };
            components.Add(c);
            Invoke(c, "Awake");
            if (activeInHierarchy) Invoke(c, "OnEnable");
            return c;
        }
        internal void Collect<T>(bool inactive, List<T> found) where T : Component
        {
            found.Clear();
            CollectInto(inactive, found);
        }
        private void CollectInto<T>(bool inactive, List<T> found) where T : Component
        {
            if (!inactive && !activeInHierarchy) return;
            foreach (var c in components) if (c is T t) found.Add(t);
            foreach (var child in transform.children) child.gameObject.CollectInto(inactive, found);
        }
        public void SetActive(bool value)
        {
            if (activeSelf == value) return;
            activeSelf = value;
            foreach (var c in components) Invoke(c, value ? "OnEnable" : "OnDisable");
        }
        internal static void Invoke(object target, string method) =>
            target.GetType().GetMethod(method, BindingFlags.NonPublic | BindingFlags.Public | BindingFlags.Instance)?.Invoke(target, null);
    }

    public sealed class PlayerPrefsException : Exception { }
    public static class PlayerPrefs
    {
        internal static bool MissingMount;
        internal static readonly Dictionary<string, object> Values = new Dictionary<string, object>();
        public static bool HasKey(string key) => !MissingMount && Values.ContainsKey(key);
        public static int GetInt(string key, int fallback = 0) => HasKey(key) && Values[key] is int value ? value : fallback;
        public static float GetFloat(string key, float fallback = 0) => HasKey(key) && Values[key] is float value ? value : fallback;
        public static string GetString(string key, string fallback = "") => HasKey(key) && Values[key] is string value ? value : fallback;
        public static void SetInt(string key, int value) { if (MissingMount) throw new PlayerPrefsException(); Values[key] = value; }
        public static void SetFloat(string key, float value) { if (MissingMount) throw new PlayerPrefsException(); Values[key] = value; }
        public static void SetString(string key, string value) { if (MissingMount) throw new PlayerPrefsException(); Values[key] = value; }
        public static void DeleteKey(string key) { if (MissingMount) throw new PlayerPrefsException(); Values.Remove(key); }
        public static void DeleteAll() { if (MissingMount) throw new PlayerPrefsException(); Values.Clear(); }
        public static void Save() { if (MissingMount) throw new PlayerPrefsException(); }
    }

    public static class Debug
    {
        public static readonly List<string> Warnings = new List<string>();
        public static void Log(object text) { }
        public static void LogWarning(object text) => Warnings.Add(text?.ToString() ?? string.Empty);
        public static void LogError(object text) => Warnings.Add(text?.ToString() ?? string.Empty);
    }

    public static class Application
    {
        public static string persistentDataPath = "";
        public static bool isPlaying = true;
        public static event Action quitting;
        public static void Quit() => quitting?.Invoke();
    }

    public static class JsonUtility
    {
        private static readonly JsonSerializerOptions options = new JsonSerializerOptions { IncludeFields = true };
        public static T FromJson<T>(string text) => JsonSerializer.Deserialize<T>(text, options);
        public static string ToJson(object value, bool pretty = false) => JsonSerializer.Serialize(value, value.GetType(), options);
    }

    public enum KeyCode
    {
        None = 0,
        A = 97, B, C, D, E, F, G, H, I, J, K, L, M, N, O, P, Q, R, S, T, U, V, W, X, Y, Z,
        Alpha0 = 48, Alpha1, Alpha2, Alpha3, Alpha4, Alpha5, Alpha6, Alpha7, Alpha8, Alpha9,
        Keypad0 = 256, Keypad1, Keypad2, Keypad3, Keypad4, Keypad5, Keypad6, Keypad7, Keypad8, Keypad9,
        F1 = 282, F2, F3, F4, F5, F6, F7, F8, F9, F10, F11, F12,
        Mouse0 = 323, Mouse1, Mouse2, Mouse3, Mouse4, Mouse5, Mouse6,
        Space = 32, Return = 13, Escape = 27, Backspace = 8, Tab = 9, Delete = 127, Insert = 277,
        Home = 278, End = 279, PageUp = 280, PageDown = 281,
        LeftShift = 304, RightShift = 303, LeftControl = 306, RightControl = 305, LeftAlt = 308, RightAlt = 307,
        UpArrow = 273, DownArrow = 274, RightArrow = 275, LeftArrow = 276,
        Comma = 44, Period = 46, Slash = 47, Backslash = 92, Semicolon = 59, Quote = 39,
        LeftBracket = 91, RightBracket = 93, Minus = 45, Equals = 61, BackQuote = 96, Menu = 319,
    }
}

namespace UnityEngine.InputSystem
{
    public enum Key { None = 0 }
    public class KeyControl { public string displayName = ""; }
    public class Keyboard
    {
        public static Keyboard current;
        public KeyControl this[Key key] => new KeyControl();
    }
}

public static class EclipseInput
{
    public static UnityEngine.InputSystem.Key MapKey(UnityEngine.KeyCode key) => UnityEngine.InputSystem.Key.None;
    public static bool GetKeyDown(UnityEngine.KeyCode key) => false;
}

namespace UnityEngine.EventSystems
{
    public class BaseEventData { }
    public class PointerEventData : BaseEventData
    {
        public enum InputButton { Left, Right, Middle }
        public InputButton button;
    }
    public class EventSystem
    {
        public static EventSystem current;
        public UnityEngine.GameObject currentSelectedGameObject;
        public void SetSelectedGameObject(UnityEngine.GameObject target) => currentSelectedGameObject = target;
    }
}

namespace UnityEngine.UI
{
    public struct Navigation
    {
        public enum Mode { None, Horizontal, Vertical, Automatic, Explicit }
        public Mode mode;
        public Selectable selectOnUp, selectOnDown, selectOnLeft, selectOnRight;
    }

    public class Selectable : UnityEngine.MonoBehaviour
    {
        public Navigation navigation = new Navigation { mode = Navigation.Mode.Automatic };
        public bool interactable = true;
        public Image targetGraphic;
        public SpriteState spriteState;
        public bool IsInteractable() => interactable;
        public bool IsActive() => isActiveAndEnabled;
        protected bool IsPressed() => false;
        protected enum SelectionState { Normal, Highlighted, Pressed, Selected, Disabled }
        protected virtual void DoStateTransition(SelectionState state, bool instant) { }
        protected virtual void Awake() { }
    }

    public struct SpriteState { public UnityEngine.Sprite disabledSprite, highlightedSprite, pressedSprite; }
    public class Image : UnityEngine.MonoBehaviour { public UnityEngine.Color color; }
    public class Button : Selectable
    {
        public sealed class ClickEvent
        {
            public event Action listeners;
            public void AddListener(Action action) => listeners += action;
            public void RemoveAllListeners() => listeners = null;
            public void Invoke() => listeners?.Invoke();
        }
        public ClickEvent onClick = new ClickEvent();
        public virtual void OnPointerDown(UnityEngine.EventSystems.PointerEventData data) { }
        public virtual void OnPointerUp(UnityEngine.EventSystems.PointerEventData data) { }
        public virtual void OnPointerClick(UnityEngine.EventSystems.PointerEventData data)
        {
            if (IsActive() && IsInteractable() && data.button == UnityEngine.EventSystems.PointerEventData.InputButton.Left)
                onClick.Invoke();
        }
        public virtual void OnSubmit(UnityEngine.EventSystems.BaseEventData data)
        {
            if (IsActive() && IsInteractable())
                onClick.Invoke();
        }
    }
}

namespace Nekki.SF2.GUI
{
    public class ResolutionImage : UnityEngine.UI.Image
    {
        public void set_SpriteName(string value) { }
        public void set_TexturePath(string value) { }
        public void SetNativeSize() { }
        public static string GetTexturePath(UnityEngine.Sprite sprite) => "";
        public static UnityEngine.Sprite GetSprite(string path, string name) => new UnityEngine.Sprite();
    }
}

namespace Eclipse.UI
{
    public static class ControlTexturePacks
    {
        public static void ApplyToSpriteSwap(UnityEngine.UI.Button button) { }
    }
}

namespace Eclipse
{
    public static class Strings
    {
        public static string Get(string key) => key == "input.unbound" ? "Unbound" : key;
        public static string Format(string key, params object[] args) => key + ":" + string.Join(",", args);
    }
}

namespace Eclipse.Platform
{
    internal static class Ps5ControllerFeedback
    {
        public static void Stop() { }
    }
}

public static class SF2DisplayFrameRate
{
    public const int LegacyUiFrames = 1;
}

public static class GamePad
{
    public enum Player { Any, One }
    public enum Button { }
    public enum Trigger { }
    public enum Stick { LeftStick, RightStick }
    public static bool GetButton(Button button, Player player) => false;
    public static float GetTrigger(Trigger trigger, Player player, bool raw) => 0f;
}
