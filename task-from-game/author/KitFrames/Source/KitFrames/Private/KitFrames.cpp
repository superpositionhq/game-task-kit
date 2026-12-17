// Development-only. Never included in a submitted project or used to award points.
#include "CoreMinimal.h"
#include "UnrealClient.h"
#include "Dom/JsonObject.h"
#include "HAL/PlatformFileManager.h"
#include "HAL/PlatformFile.h"
#include "Misc/CommandLine.h"
#include "Misc/CoreDelegates.h"
#include "Misc/FileHelper.h"
#include "Misc/Paths.h"
#include "Modules/ModuleManager.h"
#include "Serialization/JsonReader.h"
#include "Serialization/JsonSerializer.h"

namespace
{
using FRow = TSharedPtr<FJsonObject>;

FRow ParseRow(const FString& Text)
{
    FRow Row;
    const auto Reader = TJsonReaderFactory<>::Create(Text);
    if (!FJsonSerializer::Deserialize(Reader, Row)) return nullptr;
    return Row;
}

TSharedPtr<FJsonValue> AtPath(const FRow& Row, const FString& Path)
{
    TArray<FString> Parts;
    Path.ParseIntoArray(Parts, TEXT("."));
    TSharedPtr<FJsonValue> V = MakeShared<FJsonValueObject>(Row);
    for (const auto& Part : Parts)
    {
        if (!V) return nullptr;
        if (V->Type == EJson::Object) V = V->AsObject()->TryGetField(Part);
        else if (V->Type == EJson::Array && Part.IsNumeric())
        {
            const int32 I = FCString::Atoi(*Part);
            if (!V->AsArray().IsValidIndex(I)) return nullptr;
            V = V->AsArray()[I];
        }
        else return nullptr;
    }
    return V;
}

bool Hit(const FRow& Row, const FRow& Condition)
{
    const auto A = AtPath(Row, Condition->GetStringField(TEXT("field")));
    const auto B = Condition->TryGetField(TEXT("value"));
    if (!A || !B || A->Type != B->Type) return false;
    const FString Op = Condition->GetStringField(TEXT("op"));
    if (A->Type == EJson::Number)
    {
        const double X = A->AsNumber(), Y = B->AsNumber();
        if (Op == TEXT("lt")) return X < Y;
        if (Op == TEXT("gt")) return X > Y;
        if (Op == TEXT("le")) return X <= Y;
        if (Op == TEXT("ge")) return X >= Y;
        return Op == TEXT("eq") ? X == Y : X != Y;
    }
    const bool Same = A->Type == EJson::Boolean ? A->AsBool() == B->AsBool() : A->AsString() == B->AsString();
    return Op == TEXT("eq") ? Same : !Same;
}
}

class FKitFramesModule final : public IModuleInterface
{
    FString Status, Folder;
    TArray<FRow> Rules;
    TSet<int32> Fired;
    TSet<int32> WasTrue;
    int64 Cursor = 0;
    TArray<uint8> Pending;
    FDelegateHandle Hook;

    void Observe(const FRow& Row, TArray<int32>& Hits)
    {
        double T = 0;
        if (!Row || !Row->TryGetNumberField(TEXT("time"), T)) return;
        for (int32 I = 0; I < Rules.Num(); ++I)
        {
            if (Fired.Contains(I)) continue;
            const auto& Rule = Rules[I];
            const bool Prior = WasTrue.Contains(I);
            if (!Hit(Row, Rule)) { WasTrue.Remove(I); continue; }
            WasTrue.Add(I);
            if (Prior && Rule->GetBoolField(TEXT("edge"))) continue;
            if (T < Rule->GetNumberField(TEXT("after")) || T > Rule->GetNumberField(TEXT("until"))) continue;
            Fired.Add(I);
            Hits.Add(I);
        }
    }

    void Tick()
    {
        if (Fired.Num() == Rules.Num() || FScreenshotRequest::IsScreenshotRequested()) return;
        auto& Files = FPlatformFileManager::Get().GetPlatformFile();
        TUniquePtr<IFileHandle> File(Files.OpenRead(*Status, true));
        if (!File) return;
        const int64 N = File->Size() - Cursor;
        if (N <= 0 || N > 4194304 || !File->Seek(Cursor)) return;
        TArray<uint8> Bytes;
        Bytes.SetNumUninitialized(static_cast<int32>(N));
        if (!File->Read(Bytes.GetData(), N)) return;
        Cursor += N;
        TArray<int32> Hits;
        for (const uint8 C : Bytes)
        {
            if (C != 10)
            {
                if (Pending.Num() < 1048576) Pending.Add(C);
                continue;
            }
            Pending.Add(0);
            Observe(ParseRow(UTF8_TO_TCHAR(reinterpret_cast<const char*>(Pending.GetData()))), Hits);
            Pending.Reset();
        }
        if (Hits.IsEmpty()) return;
        // The engine has one pending screenshot slot. All events this tick share one capture.
        const FString Base = FString::Printf(TEXT("event-%04d.png"), Hits[0]);
        FScreenshotRequest::RequestScreenshot(FPaths::Combine(Folder, Base), false, false);
        for (const int32 I : Hits)
        {
            FFileHelper::SaveStringToFile(Base, *FPaths::Combine(Folder, FString::Printf(TEXT("hit-%04d.txt"), I)),
                FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM);
        }
    }

public:
    virtual void StartupModule() override
    {
        const TCHAR* Cmd = FCommandLine::Get();
        if (!FParse::Param(Cmd, TEXT("RenderOffscreen")) || !FParse::Value(Cmd, TEXT("KitFrames="), Folder)
            || !FParse::Value(Cmd, TEXT("StatusFile="), Status)) return;
        FString Text;
        if (!FFileHelper::LoadFileToString(Text, *FPaths::Combine(Folder, TEXT("events.jsonl")))) return;
        TArray<FString> Lines;
        Text.ParseIntoArrayLines(Lines);
        for (const FString& Line : Lines)
        {
            auto Rule = ParseRow(Line);
            if (!Rule || Rules.Num() >= 64) return;
            Rules.Add(Rule);
        }
        Hook = FCoreDelegates::OnEndFrame.AddRaw(this, &FKitFramesModule::Tick);
    }
    virtual void ShutdownModule() override
    {
        if (Hook.IsValid()) FCoreDelegates::OnEndFrame.Remove(Hook);
    }
};

IMPLEMENT_MODULE(FKitFramesModule, KitFrames)
