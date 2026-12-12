// ShipMesh Link for Unity (2021.3+). Put here by the ShipMesh Blender add-on:
// <project>/Assets/Editor/ShipMeshLink.cs. Nothing to click: a mesh sent from Blender is copied
// with its textures into Assets/ShipMesh/<name>, imported, and the first time placed in the open
// scene. Sending again overwrites the files; Unity reimports and the scene instances update.
// Exchange: files in a shared folder, same protocol as shipmesh/link.py in the Blender add-on.
#if UNITY_EDITOR
using System;
using System.IO;
using System.Linq;
using System.Text.RegularExpressions;
using UnityEditor;
using UnityEngine;

[InitializeOnLoad]
public static class ShipMeshLink
{
    public const string PLUGIN_VERSION = "0.3.0";  // bumped with every change; Blender updates this copy
    const string App = "unity";
    const int Protocol = 1;
    static double nextPoll, nextBeat;

    [Serializable]
    class MatMaps
    {
        public string name;
        public string albedo;
        public string normal;
        public string roughness;
        public string metalness;
        public string alpha;
    }

    [Serializable]
    class Msg
    {
        public int protocol;
        public string action;
        public string key;
        public string mesh;
        public string[] textures;
        public MatMaps[] materials;
    }

    static ShipMeshLink()
    {
        EditorApplication.update += Tick;
        EditorApplication.quitting += () => WriteStatus(true);
        Debug.Log("[ShipMesh Link] " + PLUGIN_VERSION + " ready");  // runs after every script reload
    }

    static string Root()
    {
        var custom = Environment.GetEnvironmentVariable("SHIPMESH_LINK_DIR");
        if (!string.IsNullOrEmpty(custom)) return custom;
        string home = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
        string b;
        if (Application.platform == RuntimePlatform.WindowsEditor)
            b = Environment.GetEnvironmentVariable("LOCALAPPDATA") ?? Path.Combine(home, "AppData", "Local");
        else if (Application.platform == RuntimePlatform.OSXEditor)
            b = Path.Combine(home, "Library", "Application Support");
        else
            b = Environment.GetEnvironmentVariable("XDG_DATA_HOME") ?? Path.Combine(home, ".local", "share");
        return Path.Combine(b, "ShipMesh", "Link");
    }

    static double Now() { return (DateTime.UtcNow - new DateTime(1970, 1, 1)).TotalSeconds; }

    static void WriteStatus(bool closed)
    {
        try
        {
            string dir = Path.Combine(Root(), "status");
            Directory.CreateDirectory(dir);
            string json = "{\"app\": \"unity\", \"plugin\": \"" + PLUGIN_VERSION + "\", \"protocol\": 1, \"time\": "
                          + Now().ToString(System.Globalization.CultureInfo.InvariantCulture)
                          + (closed ? ", \"closed\": true" : "") + "}";
            string path = Path.Combine(dir, App + ".json");
            File.WriteAllText(path + ".tmp", json);
            if (File.Exists(path)) File.Delete(path);
            File.Move(path + ".tmp", path);
        }
        catch (Exception) { }
    }

    static void Log(string text)
    {
        Debug.Log("[ShipMesh Link] " + text);
        try
        {
            string dir = Path.Combine(Root(), "logs");
            Directory.CreateDirectory(dir);
            File.AppendAllText(Path.Combine(dir, "unity.log"), DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss ") + text + "\n");
        }
        catch (Exception) { }
    }

    static void Tick()
    {
        double now = EditorApplication.timeSinceStartup;
        if (now < nextPoll) return;
        nextPoll = now + 0.5;
        if (now > nextBeat) { nextBeat = now + 1.0; WriteStatus(false); }
        if (EditorApplication.isCompiling || EditorApplication.isUpdating || EditorApplication.isPlayingOrWillChangePlaymode)
            return;
        string inbox = Path.Combine(Root(), App, "inbox");
        if (!Directory.Exists(inbox)) return;
        // Sends queued while Unity was starting: only the newest per model is imported.
        var files = Directory.GetFiles(inbox, "*.json").OrderBy(x => x).ToArray();
        var msgs = new System.Collections.Generic.List<Msg>();
        foreach (var f in files)
        {
            Msg m = null;
            try { m = JsonUtility.FromJson<Msg>(File.ReadAllText(f)); } catch (Exception) { }
            try { File.Delete(f); } catch (Exception) { }
            if (m != null && m.protocol == Protocol && m.action == "mesh")
            {
                msgs.RemoveAll(x => x.key == m.key);
                msgs.Add(m);
            }
            else Log("Ignored a message");
        }
        foreach (var m in msgs)
        {
            try { Handle(m); }
            catch (Exception ex) { Log("Link error: " + ex.Message); }
        }
    }

    // ---- Materials ------------------------------------------------------------------------
    // The FBX's own materials are read-only and Unity ignores roughness. ShipMesh makes real
    // materials in Assets/ShipMesh/<name>/Materials (made once: your later edits stay; the
    // textures are set again on every send) and remaps the model to them.

    static string PipelineName()
    {
        var rp = UnityEngine.Rendering.GraphicsSettings.currentRenderPipeline;
        if (rp == null) return "Built-in";
        string n = rp.GetType().Name;
        if (n.Contains("Universal")) return "URP";
        if (n.Contains("HD")) return "HDRP";
        return n;
    }

    static Shader PickShader(string pipeline)
    {
        Shader s = null;
        if (pipeline == "URP") s = Shader.Find("Universal Render Pipeline/Lit");
        else if (pipeline == "HDRP") s = Shader.Find("HDRP/Lit");
        return s != null ? s : Shader.Find("Standard");
    }

    static Texture2D LoadTex(string rel, string source)
    {
        if (string.IsNullOrEmpty(source)) return null;
        return AssetDatabase.LoadAssetAtPath<Texture2D>(rel + "/Textures/" + Path.GetFileName(source));
    }

    static Texture2D ReadPng(string path)
    {
        if (string.IsNullOrEmpty(path) || !File.Exists(path)) return null;
        var t = new Texture2D(2, 2, TextureFormat.RGBA32, false, true);
        return t.LoadImage(File.ReadAllBytes(path)) ? t : null;
    }

    // Unity's metallic map: metal in R, smoothness (1 - roughness) in A.
    static string MetallicSmoothness(string rel, MatMaps md)
    {
        var rough = ReadPng(md.roughness);
        var metal = ReadPng(md.metalness);
        if (rough == null && metal == null) return null;
        int w = metal != null ? metal.width : rough.width, h = metal != null ? metal.height : rough.height;
        var outTex = new Texture2D(w, h, TextureFormat.RGBA32, false, true);
        var px = new Color[w * h];
        for (int y = 0; y < h; y++)
            for (int x = 0; x < w; x++)
            {
                float u = (x + 0.5f) / w, v = (y + 0.5f) / h;
                float m = metal != null ? metal.GetPixelBilinear(u, v).r : 0f;
                float r = rough != null ? rough.GetPixelBilinear(u, v).r : 0.5f;
                px[y * w + x] = new Color(m, m, m, 1f - r);
            }
        outTex.SetPixels(px);
        string file = rel + "/Textures/" + Safe(md.name) + "_MetallicSmoothness.png";
        File.WriteAllBytes(Path.Combine(Directory.GetCurrentDirectory(), file), outTex.EncodeToPNG());
        AssetDatabase.ImportAsset(file, ImportAssetOptions.ForceUpdate);
        var ti = AssetImporter.GetAtPath(file) as TextureImporter;
        if (ti != null && ti.sRGBTexture) { ti.sRGBTexture = false; ti.SaveAndReimport(); }
        return file;
    }

    static void SetTex(Material mat, Texture tex, params string[] props)
    {
        if (tex == null) return;
        foreach (var p in props) if (mat.HasProperty(p)) mat.SetTexture(p, tex);
    }

    static int BuildMaterials(Msg m, string rel, string assetPath)
    {
        if (m.materials == null || m.materials.Length == 0) return 0;
        var mi = AssetImporter.GetAtPath(assetPath) as ModelImporter;
        if (mi == null) return 0;
        string pipeline = PipelineName();
        string matDir = rel + "/Materials";
        Directory.CreateDirectory(Path.Combine(Directory.GetCurrentDirectory(), matDir));
        AssetDatabase.Refresh();
        int n = 0;
        foreach (var md in m.materials)
        {
            if (md == null || string.IsNullOrEmpty(md.name)) continue;
            string mp = matDir + "/" + Safe(md.name) + ".mat";
            var mat = AssetDatabase.LoadAssetAtPath<Material>(mp);
            if (mat == null)
            {
                mat = new Material(PickShader(pipeline));
                AssetDatabase.CreateAsset(mat, mp);
            }
            SetTex(mat, LoadTex(rel, md.albedo), "_BaseMap", "_MainTex", "_BaseColorMap");
            var normal = LoadTex(rel, md.normal);
            if (normal != null)
            {
                SetTex(mat, normal, "_BumpMap", "_NormalMap");
                mat.EnableKeyword("_NORMALMAP");
            }
            if (pipeline != "HDRP")
            {
                string ms = MetallicSmoothness(rel, md);
                var msTex = ms != null ? AssetDatabase.LoadAssetAtPath<Texture2D>(ms) : null;
                if (msTex != null)
                {
                    SetTex(mat, msTex, "_MetallicGlossMap");
                    mat.EnableKeyword(pipeline == "URP" ? "_METALLICSPECGLOSSMAP" : "_METALLICGLOSSMAP");
                    if (mat.HasProperty("_GlossMapScale")) mat.SetFloat("_GlossMapScale", 1f);
                    if (mat.HasProperty("_Smoothness")) mat.SetFloat("_Smoothness", 1f);
                    if (mat.HasProperty("_Metallic")) mat.SetFloat("_Metallic", 1f);
                }
            }
            EditorUtility.SetDirty(mat);
            mi.AddRemap(new AssetImporter.SourceAssetIdentifier(typeof(Material), md.name), mat);
            n++;
        }
        AssetDatabase.SaveAssets();
        mi.SaveAndReimport();
        return n;
    }

    // ---- Back to Blender ---------------------------------------------------------------------
    // Needs Unity's FBX Exporter package; the first use adds it to the project.

    [MenuItem("ShipMesh/Send selection to Blender")]
    [MenuItem("GameObject/ShipMesh/Send to Blender", false, 49)]
    static void SendSelection()
    {
        var roots = Selection.gameObjects.Where(g => g.transform.parent == null || !Selection.gameObjects.Contains(g.transform.parent.gameObject)).ToArray();
        if (roots.Length == 0) { Log("Select what to send first"); return; }
        var exporter = Type.GetType("UnityEditor.Formats.Fbx.Exporter.ModelExporter, Unity.Formats.Fbx.Editor");
        if (exporter == null)
        {
            UnityEditor.PackageManager.Client.Add("com.unity.formats.fbx");
            Log("Adding Unity's FBX Exporter package - send again once Unity has finished");
            return;
        }
        var export = exporter.GetMethod("ExportObjects", new[] { typeof(string), typeof(UnityEngine.Object[]) });
        foreach (var go in roots)
        {
            string key = KeyOf(go);
            string folder = Path.Combine(Root(), "assets", key);
            Directory.CreateDirectory(folder);
            string path = Path.Combine(folder, key + "_from_unity.fbx");
            try { export.Invoke(null, new object[] { path, new UnityEngine.Object[] { go } }); }
            catch (Exception ex) { Log("Could not export '" + key + "': " + ex.Message); continue; }
            if (!File.Exists(path)) { Log("Could not export '" + key + "'"); continue; }
            SendToBlender(key, path);
            Log("Sent '" + key + "' to Blender");
        }
    }

    static string KeyOf(GameObject go)
    {
        var src = PrefabUtility.GetCorrespondingObjectFromSource(go);
        string p = src != null ? AssetDatabase.GetAssetPath(src) : "";
        var m = Regex.Match(p ?? "", "^Assets/ShipMesh/([^/]+)/");
        return m.Success ? m.Groups[1].Value : Safe(go.name);
    }

    static string Esc(string s) { return (s ?? "").Replace("\\", "\\\\").Replace("\"", "\\\""); }

    static void SendToBlender(string key, string fbx)
    {
        string id = DateTime.UtcNow.Ticks.ToString() + "_" + Guid.NewGuid().ToString("N").Substring(0, 6);
        string json = "{\"protocol\": 1, \"id\": \"" + id + "\", \"action\": \"mesh_back\", \"to\": \"blender\", "
                      + "\"from\": \"unity\", \"time\": " + Now().ToString(System.Globalization.CultureInfo.InvariantCulture)
                      + ", \"key\": \"" + Esc(key) + "\", \"fbx\": \"" + Esc(fbx) + "\"}";
        string dir = Path.Combine(Root(), "blender", "inbox");
        Directory.CreateDirectory(dir);
        string path = Path.Combine(dir, id + ".json");
        File.WriteAllText(path + ".tmp", json);
        File.Move(path + ".tmp", path);
    }

    static string Safe(string key)
    {
        key = Regex.Replace((key ?? "").Trim(), "[^A-Za-z0-9_.-]+", "_").Trim('.', '_');
        return key.Length > 0 ? key : "asset";
    }

    static void Handle(Msg m)
    {
        if (string.IsNullOrEmpty(m.mesh) || !File.Exists(m.mesh)) { Log("Mesh not found: " + m.mesh); return; }
        string key = Safe(m.key);
        string rel = "Assets/ShipMesh/" + key;
        string abs = Path.Combine(Directory.GetCurrentDirectory(), rel);
        Directory.CreateDirectory(Path.Combine(abs, "Textures"));
        string assetPath = rel + "/" + key + ".fbx";
        bool existed = File.Exists(assetPath);
        File.Copy(m.mesh, Path.Combine(abs, key + ".fbx"), true);
        int nTex = 0;
        foreach (var t in m.textures ?? new string[0])
        {
            if (string.IsNullOrEmpty(t) || !File.Exists(t)) continue;
            File.Copy(t, Path.Combine(abs, "Textures", Path.GetFileName(t)), true);
            nTex++;
        }
        AssetDatabase.Refresh();
        // Textures first: normal maps as Normal Map, data maps without sRGB, then the model finds them.
        foreach (var t in m.textures ?? new string[0])
        {
            string p = rel + "/Textures/" + Path.GetFileName(t);
            var ti = AssetImporter.GetAtPath(p) as TextureImporter;
            if (ti == null) continue;
            string n = Path.GetFileNameWithoutExtension(p).ToLowerInvariant();
            bool changed = false;
            if (n.Contains("normal") && ti.textureType != TextureImporterType.NormalMap) { ti.textureType = TextureImporterType.NormalMap; changed = true; }
            else if ((n.Contains("rough") || n.Contains("metal") || n.Contains("height") || n.Contains("ao")
                      || n.Contains("occlusion")) && ti.sRGBTexture) { ti.sRGBTexture = false; changed = true; }
            if (changed) ti.SaveAndReimport();
        }
        AssetDatabase.ImportAsset(assetPath, ImportAssetOptions.ForceUpdate);
        int nMat = BuildMaterials(m, rel, assetPath);
        var prefab = AssetDatabase.LoadAssetAtPath<GameObject>(assetPath);
        if (prefab == null) { Log("Unity could not import " + assetPath + " - see the Console"); return; }
        bool inScene = UnityEngine.Object.FindObjectsByType<GameObject>(FindObjectsSortMode.None)
            .Any(g => PrefabUtility.GetCorrespondingObjectFromSource(g) == prefab);
        if (!inScene)
        {
            var go = (GameObject)PrefabUtility.InstantiatePrefab(prefab);
            go.name = key;
            Undo.RegisterCreatedObjectUndo(go, "ShipMesh: " + key);
            Selection.activeGameObject = go;
            if (SceneView.lastActiveSceneView != null) SceneView.lastActiveSceneView.FrameSelected();
        }
        EditorGUIUtility.PingObject(prefab);
        Log((existed ? "Updated" : "Imported") + " '" + key + "' into " + rel + " (" + nTex + " texture(s), "
            + nMat + " material(s) " + PipelineName() + ")");
    }
}
#endif
