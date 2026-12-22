#pragma once
// PoseTrace 1. Header only, C++17. File ownership and replay timing stay with the caller.
#include <charconv>
#include <cmath>
#include <cstdint>
#include <string>
#include <string_view>

namespace PoseTrace {
class Frame final {
    std::string Prefix, Joints, Held = "[\"\",\"\"]", State = "[\"idle\",0,0,\"rest\",false]";
    bool Valid = true;

    void Id(std::string& Out, std::string_view Name) {
        if (Name.size() > 80) { Valid = false; return; }
        Out.push_back('"');
        for (const char C : Name) {
            if ((C >= 'a' && C <= 'z') || (C >= 'A' && C <= 'Z') ||
                (C >= '0' && C <= '9') || C == '_' || C == '.' || C == '-') Out.push_back(C);
            else Valid = false;
        }
        Out.push_back('"');
    }
    void Number(std::string& Out, double Value) {
        if (!std::isfinite(Value)) { Valid = false; return; }
        char Buffer[64];
        const auto Result = std::to_chars(Buffer, Buffer + sizeof(Buffer), Value, std::chars_format::general, 15);
        if (Result.ec != std::errc{}) { Valid = false; return; }
        Out.append(Buffer, static_cast<std::size_t>(Result.ptr - Buffer));
    }
public:
    Frame(std::string_view Session, std::int64_t Tick, std::string_view Actor, std::int64_t Spawn,
          int Width, int Height, const double (&Matrix)[12]) {
        if (Tick < 0 || Spawn < 0 || Session.empty() || Actor.empty() || Width < 1 || Height < 1) Valid = false;
        Prefix.reserve(480);
        Joints.reserve(2200);
        Prefix = "{\"v\":1,\"session\":";
        Id(Prefix, Session);
        Prefix += ",\"tick\":" + std::to_string(Tick) + ",\"actor\":";
        Id(Prefix, Actor);
        Prefix += ",\"spawn\":" + std::to_string(Spawn) + ",\"size\":[" +
            std::to_string(Width) + "," + std::to_string(Height) + "],\"projection\":[";
        for (int I=0; I<12; ++I) {
            if (I) Prefix.push_back(',');
            Number(Prefix, Matrix[I]);
        }
        Prefix += "],\"joints\":[";
    }
    void Joint(std::string_view Role, std::string_view Parent, std::string_view Kind, std::string_view Source,
               double X, double Y, double Z, double Qx=0, double Qy=0, double Qz=0, double Qw=1) {
        if (Role.empty() || Source.empty() || Role == Parent) Valid = false;
        if (!Joints.empty()) Joints.push_back(',');
        Joints.push_back('[');
        Id(Joints, Role);
        for (const auto& S : {Parent, Kind, Source}) { Joints.push_back(','); Id(Joints, S); }
        for (const double D : {X,Y,Z,Qx,Qy,Qz,Qw}) { Joints.push_back(','); Number(Joints, D); }
        Joints.push_back(']');
    }
    void Weapon(std::string_view Name, std::string_view Attachment) {
        if (Name.empty() != Attachment.empty()) Valid = false;
        Held = "[";
        Id(Held, Name); Held.push_back(','); Id(Held, Attachment); Held.push_back(']');
    }
    void Action(std::string_view Name, std::int64_t ActionId, int Style, std::string_view Phase, bool Marker) {
        if (ActionId < 0 || Style < 0 || Name.empty() || Phase.empty()) Valid = false;
        State = "[";
        Id(State, Name); State += "," + std::to_string(ActionId) + "," + std::to_string(Style) + ",";
        Id(State, Phase);
        State += Marker ? ",true]" : ",false]";
    }
    bool Good() const { return Valid && !Joints.empty(); }
    std::string Line() const {
        if (!Good()) return {};
        return Prefix + Joints + "],\"weapon\":" + Held + ",\"action\":" + State + "}\n";
    }
};
} // namespace PoseTrace
