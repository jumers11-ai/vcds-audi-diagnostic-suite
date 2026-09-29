namespace WWDIAG.Core.Models;

/// <summary>A failure as reported by the engine: what failed, where, why, and what to do next.</summary>
public sealed record EngineError
{
    public string Code { get; init; } = "E_INTERNAL";
    public string Title { get; init; } = "";
    public string What { get; init; } = "";
    public string Interface { get; init; } = "";
    public string Reason { get; init; } = "";
    public string Details { get; init; } = "";
    public string Action { get; init; } = "";
    public bool Recoverable { get; init; } = true;

    public static EngineError Local(string code, string title, string what, string reason, string action, string details = "")
    {
        return new EngineError
        {
            Code = code,
            Title = title,
            What = what,
            Reason = reason,
            Action = action,
            Details = details,
        };
    }
}

/// <summary>Exception form of <see cref="EngineError"/>; the message is safe to show to a user.</summary>
public sealed class EngineException : Exception
{
    public EngineException(EngineError error)
        : base(string.IsNullOrEmpty(error.What) ? error.Title : error.Title + ": " + error.What)
    {
        Error = error;
    }

    public EngineError Error { get; }
}
