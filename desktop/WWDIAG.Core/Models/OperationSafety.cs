namespace WWDIAG.Core.Models;

/// <summary>Read never changes the vehicle; Write and Dangerous need explicit confirmation.</summary>
public enum OperationSafety
{
    Read,
    Write,
    Dangerous,
}

public static class OperationSafetyParser
{
    public static OperationSafety Parse(string? value)
    {
        switch ((value ?? "").ToLowerInvariant())
        {
            case "write":
                return OperationSafety.Write;
            case "dangerous":
                return OperationSafety.Dangerous;
            default:
                return OperationSafety.Read;
        }
    }
}
