using UnityEditor;
using UnityEngine;

public static class AfterglowPrepareProbe
{
    public static void Run()
    {
        AfterglowBuilder.Prepare();
        AssetDatabase.SaveAssets();
        AssetDatabase.Refresh();
        UdonSharp.Compiler.UdonSharpCompilerV1.CompileSync();
        if (UdonSharp.UdonSharpProgramAsset.AnyUdonSharpScriptHasError())
            throw new System.InvalidOperationException("Prepare compile failed");
        AssetDatabase.SaveAssets();
        Debug.Log("[AfterglowPrepare] PASS");
    }
}
