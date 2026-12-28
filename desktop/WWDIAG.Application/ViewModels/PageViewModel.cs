using WWDIAG.Application.Mvvm;
using WWDIAG.Application.Services;
using WWDIAG.Core.Abstractions;
using WWDIAG.Core.Models;

namespace WWDIAG.Application.ViewModels;

/// <summary>A simple label/value pair for detail lists.</summary>
public sealed class KeyValueRow
{
    public KeyValueRow(string key, string value)
    {
        Key = key;
        Value = value;
    }

    public string Key { get; }
    public string Value { get; }
}

/// <summary>Base of every page: engine access, shared workspace, busy flag and structured error display.</summary>
public abstract class PageViewModel : ObservableObject
{
    private bool _isBusy;
    private UserFacingError? _error;

    protected PageViewModel(string id, string title, string icon, IEngineApi api, WorkspaceState workspace, IUiDispatcher ui)
    {
        Id = id;
        Title = title;
        Icon = icon;
        Api = api;
        Workspace = workspace;
        Ui = ui;
        DismissErrorCommand = new RelayCommand(() => Error = null);
    }

    public string Id { get; }
    public string Title { get; }

    /// <summary>Key of a geometry resource in Themes/Icons.xaml.</summary>
    public string Icon { get; }

    public WorkspaceState Workspace { get; }
    protected IEngineApi Api { get; }
    protected IUiDispatcher Ui { get; }

    public RelayCommand DismissErrorCommand { get; }

    public bool IsBusy
    {
        get => _isBusy;
        protected set => SetProperty(ref _isBusy, value);
    }

    public UserFacingError? Error
    {
        get => _error;
        protected set
        {
            if (SetProperty(ref _error, value))
            {
                OnPropertyChanged(nameof(HasError));
            }
        }
    }

    public bool HasError => _error != null;

    /// <summary>Called by the shell every time the page is shown; load what the page needs from the engine.</summary>
    public virtual Task ActivateAsync()
    {
        return Task.CompletedTask;
    }

    protected void ReportError(Exception exception)
    {
        Error = ErrorPresenter.Present(exception);
        IsBusy = false;
    }

    protected AsyncRelayCommand Command(Func<CancellationToken, Task> execute, Func<bool>? canExecute = null)
    {
        return new AsyncRelayCommand(execute, ReportError, canExecute);
    }
}
