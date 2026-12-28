using WWDIAG.Core.Models;

namespace WWDIAG.Application.Services;

/// <summary>What the UI shows for a failure. Never a stack trace: technical text is a separate, collapsed field.</summary>
public sealed record UserFacingError(
    string Code,
    string Title,
    string What,
    string Interface,
    string Reason,
    string Action,
    string Technical)
{
    public bool HasWhat => !string.IsNullOrWhiteSpace(What);
    public bool HasInterface => !string.IsNullOrWhiteSpace(Interface);
    public bool HasReason => !string.IsNullOrWhiteSpace(Reason);
    public bool HasAction => !string.IsNullOrWhiteSpace(Action);
    public bool HasTechnical => !string.IsNullOrWhiteSpace(Technical);
}

public static class ErrorPresenter
{
    public static UserFacingError Present(Exception exception)
    {
        if (exception is EngineException engine)
        {
            return FromEngine(engine.Error);
        }

        if (exception is AggregateException aggregate && aggregate.InnerException != null)
        {
            return Present(aggregate.InnerException);
        }

        // Anything else is unexpected: say so plainly and keep the technical text out of the main message.
        return new UserFacingError(
            "E_UI_UNEXPECTED",
            "Something went wrong",
            "The application hit an unexpected condition.",
            "",
            "",
            "Try again. If it keeps happening, open the Logs page and export the log.",
            exception.GetType().Name + ": " + exception.Message);
    }

    public static UserFacingError FromEngine(EngineError error)
    {
        return new UserFacingError(error.Code, error.Title, error.What, error.Interface, error.Reason, error.Action, error.Details);
    }
}
