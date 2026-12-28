using System.Globalization;
using System.Text.Json;

namespace WWDIAG.Core.Models;

/// <summary>Turns engine metric keys and JSON values into display text. Units are the SAE J1979 units of each PID.</summary>
public static class MetricFormatting
{
    // Keys the engine adds for compatibility with the original session files; the long PID names carry the same values.
    private static readonly HashSet<string> LegacyAliases = new HashSet<string>
    {
        "rpm", "speed_kmh", "coolant_c", "intake_air_c", "throttle_pct", "fuel_level_pct", "control_module_voltage_v", "odometer_km",
    };

    private static readonly Dictionary<string, string> Units = new Dictionary<string, string>
    {
        ["engine_rpm"] = "rpm",
        ["vehicle_speed"] = "km/h",
        ["engine_coolant_temperature"] = "°C",
        ["intake_air_temperature"] = "°C",
        ["ambient_air_temperature"] = "°C",
        ["engine_oil_temperature"] = "°C",
        ["calculated_engine_load"] = "%",
        ["absolute_load_value"] = "%",
        ["throttle_position"] = "%",
        ["relative_throttle_position"] = "%",
        ["fuel_tank_level"] = "%",
        ["short_term_fuel_trim_bank_1"] = "%",
        ["long_term_fuel_trim_bank_1"] = "%",
        ["short_term_fuel_trim_bank_2"] = "%",
        ["long_term_fuel_trim_bank_2"] = "%",
        ["commanded_egr"] = "%",
        ["timing_advance"] = "°",
        ["maf_air_flow_rate"] = "g/s",
        ["intake_manifold_absolute_pressure"] = "kPa",
        ["absolute_barometric_pressure"] = "kPa",
        ["fuel_pressure_gauge"] = "kPa",
        ["fuel_rail_gauge_pressure"] = "kPa",
        ["control_module_voltage"] = "V",
    };

    public static bool IsLegacyAlias(string key)
    {
        return LegacyAliases.Contains(key);
    }

    public static string Unit(string key)
    {
        return Units.TryGetValue(key, out var unit) ? unit : "";
    }

    public static string Humanize(string key)
    {
        if (string.IsNullOrEmpty(key))
        {
            return key;
        }
        var text = key.Replace('_', ' ').Trim();
        return char.ToUpperInvariant(text[0]) + text.Substring(1);
    }

    public static string Format(JsonElement value)
    {
        switch (value.ValueKind)
        {
            case JsonValueKind.Number:
                if (value.TryGetInt64(out var whole))
                {
                    return whole.ToString(CultureInfo.InvariantCulture);
                }
                return value.GetDouble().ToString("0.##", CultureInfo.InvariantCulture);
            case JsonValueKind.String:
                return value.GetString() ?? "";
            case JsonValueKind.True:
                return "yes";
            case JsonValueKind.False:
                return "no";
            case JsonValueKind.Null:
            case JsonValueKind.Undefined:
                return "—";
            case JsonValueKind.Array:
                var parts = new List<string>();
                foreach (var item in value.EnumerateArray())
                {
                    parts.Add(Format(item));
                }
                return string.Join(", ", parts);
            default:
                return value.GetRawText();
        }
    }
}
