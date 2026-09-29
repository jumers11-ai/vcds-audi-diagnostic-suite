namespace WWDIAG.Application.Services;

/// <summary>Marshals work onto the UI thread (WPF Dispatcher in the app, immediate in tests).</summary>
public interface IUiDispatcher
{
    void Post(Action action);
}

public sealed record ConfirmDialogModel(
    string Title,
    string Message,
    IReadOnlyList<string> Warnings,
    string ConfirmText,
    bool IsDangerous,
    string? Badge = null);

/// <summary>Asks the user for an explicit decision. Write and dangerous operations never run without it.</summary>
public interface IDialogService
{
    Task<bool> ConfirmAsync(ConfirmDialogModel model);
}

public interface INavigator
{
    void Navigate(string pageId);
}

/// <summary>Lets pages navigate before the shell exists (breaks the construction cycle in the composition root).</summary>
public sealed class NavigatorProxy : INavigator
{
    public INavigator? Target { get; set; }

    public void Navigate(string pageId)
    {
        Target?.Navigate(pageId);
    }
}
