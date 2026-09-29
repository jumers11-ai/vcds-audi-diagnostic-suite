using System.Text.Json;
using System.Text.Json.Serialization;

namespace WWDIAG.Core.Models;

/// <summary>JSON settings shared by every engine message: snake_case names, tolerant reading.</summary>
public static class EngineJson
{
    public static readonly JsonSerializerOptions Options = new JsonSerializerOptions
    {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
        PropertyNameCaseInsensitive = true,
        DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull,
    };

    public static T? Deserialize<T>(JsonElement element)
    {
        return JsonSerializer.Deserialize<T>(element.GetRawText(), Options);
    }
}
