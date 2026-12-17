// Optional public input adapter for NEW tasks. No policy, grader or score in the game.
// Simulated key delivery adapted from GameFactory TaskProbe.cpp (40b6cf6, lines 664-668).
#pragma once
#include "CoreMinimal.h"
#include "GameFramework/PlayerController.h"
#include "GameFramework/Pawn.h"
#include "Components/PrimitiveComponent.h"
#include "Misc/App.h"
#include "Misc/CommandLine.h"
#include "Misc/FileHelper.h"
#include "Misc/Paths.h"
#include "HAL/FileManager.h"
#include "Dom/JsonObject.h"
#include "Serialization/JsonSerializer.h"
#include "Policies/CondensedJsonPrintPolicy.h"

class FKitRoute
{
    FString Folder;
    int32 Frame = 0;
    int32 Steps = 0;
    int32 Fps = 0;

    bool Publish(const TCHAR* Name, const FString& Body) const
    {
        const FString Path = Folder / Name;
        const FString Temp = Path + TEXT(".pending");
        return FFileHelper::SaveStringToFile(Body, *Temp, FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM)
            && IFileManager::Get().Move(*Path, *Temp, false, false, false, true);
    }

public:
    enum class EResult { Inactive, Applied, Complete, Error };

    FKitRoute()
    {
        const TCHAR* Cmd = FCommandLine::Get();
        if (FParse::Param(Cmd, TEXT("nullrhi")) && FParse::Param(Cmd, TEXT("UseFixedTimeStep"))
            && FParse::Value(Cmd, TEXT("KitRoute="), Folder))
        {
            FParse::Value(Cmd, TEXT("KitSteps="), Steps);
            FParse::Value(Cmd, TEXT("FPS="), Fps);
        }
    }

    // Optional world measurements. Distance is from the pawn origin to the target's collision.
    static bool Measure(const APawn& Pawn, const UPrimitiveComponent& Target, FJsonObject& Row)
    {
        const FVector Here = Pawn.GetActorLocation();
        FVector Closest;
        const float Gap = Target.GetClosestPointOnCollision(Here, Closest);
        if (Gap < 0 || !FMath::IsFinite(Gap)) return false;
        const FVector Delta = Target.GetComponentLocation() - Here;
        Row.SetNumberField(TEXT("range_cm"), Gap);
        Row.SetNumberField(TEXT("turn_deg"), FRotator::NormalizeAxis(Delta.Rotation().Yaw - Pawn.GetControlRotation().Yaw));
        return true;
    }

    // Called once before input each game step. The caller owns the allowlist, never the reply file.
    EResult Step(APlayerController& PC, const TSharedRef<FJsonObject>& Row, const TArray<FKey>& Allowed)
    {
        if (Folder.IsEmpty()) return EResult::Inactive;
        if (Steps < 2 || Steps > 7200 || Fps < 1 || Fps > 120 || !FApp::UseFixedTimeStep()
            || FMath::Abs(FApp::GetDeltaTime() * Fps - 1.) > .001) return EResult::Error;
        if (Frame == Steps)
            return Publish(TEXT("complete.txt"), FString::FromInt(Frame)) ? EResult::Complete : EResult::Error;

        Row->SetNumberField(TEXT("frame"), Frame);
        FString Data;
        auto Writer = TJsonWriterFactory<TCHAR, TCondensedJsonPrintPolicy<TCHAR>>::Create(&Data);
        if (!FJsonSerializer::Serialize(Row, Writer) || Data.Len() > 16000
            || !Publish(TEXT("observe.json"), Data)) return EResult::Error;
        const FString Reply = Folder / TEXT("reply.txt");
        const double Limit = FPlatformTime::Seconds() + 15.;
        FString Body;
        for (;;)
        {
            if (FPlatformTime::Seconds() >= Limit || IsEngineExitRequested()) return EResult::Error;
            const int64 Size = IFileManager::Get().FileSize(*Reply);
            if (Size > 16384) return EResult::Error;
            if (Size > 0 && FFileHelper::LoadFileToString(Body, *Reply)) break;
            FPlatformProcess::SleepNoStats(.001f);
        }
        if (!IFileManager::Get().Delete(*Reply, true)) return EResult::Error;
        TArray<FString> Lines;
        Body.ParseIntoArrayLines(Lines);
        if (Lines.IsEmpty() || Lines[0] != FString::FromInt(Frame)) return EResult::Error;
        for (int32 I = 1; I < Lines.Num(); ++I)
        {
            FString Kind, Name;
            if (!Lines[I].Split(TEXT(" "), &Kind, &Name)) return EResult::Error;
            const FKey* Key = Allowed.FindByPredicate([&](const FKey& K){ return K.ToString() == Name; });
            if (!Key || !Key->IsValid() || (Kind != TEXT("down") && Kind != TEXT("up"))) return EResult::Error;
            const bool Press = Kind == TEXT("down");
            PC.InputKey(FInputKeyEventArgs::CreateSimulated(*Key,
                Press ? IE_Pressed : IE_Released, Press ? 1.f : 0.f));
        }
        ++Frame;
        return EResult::Applied;
    }
};
