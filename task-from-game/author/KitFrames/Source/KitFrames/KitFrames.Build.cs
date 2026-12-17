using UnrealBuildTool;
public class KitFrames : ModuleRules
{
    public KitFrames(ReadOnlyTargetRules Target) : base(Target)
    {
        PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;
        PrivateDependencyModuleNames.AddRange(new [] {"Core", "CoreUObject", "Engine", "Json",
            "ApplicationCore", "InputCore", "RenderCore", "RHI", "TypedElementFramework"});
    }
}
