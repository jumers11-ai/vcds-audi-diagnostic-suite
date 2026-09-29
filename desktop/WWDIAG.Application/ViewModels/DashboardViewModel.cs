using System.Collections.ObjectModel;
using WWDIAG.Application.Mvvm;
using WWDIAG.Application.Services;
using WWDIAG.Core.Abstractions;
using WWDIAG.Core.Models;

namespace WWDIAG.Application.ViewModels;

public sealed class StatusCount
{
    public StatusCount(string status, int count)
    {
        Status = status;
        Label = status.Replace('_', ' ').ToLowerInvariant();
        Count = count;
    }

    public string Status { get; }
    public string Label { get; }
    public int Count { get; }
}

public sealed class DashboardViewModel : PageViewModel
{
    private readonly INavigator _navigator;

    public DashboardViewModel(IEngineApi api, WorkspaceState workspace, IUiDispatcher ui, INavigator navigator)
        : base("dashboard", "Dashboard", "IconHome", api, workspace, ui)
    {
        _navigator = navigator;
        GoCommand = new RelayCommand(parameter =>
        {
            if (parameter is string pageId)
            {
                _navigator.Navigate(pageId);
            }
        });
        RefreshCommand = Command(_ => LoadAsync());
    }

    public RelayCommand GoCommand { get; }
    public AsyncRelayCommand RefreshCommand { get; }
    public ObservableCollection<SessionSummary> Recent { get; } = new ObservableCollection<SessionSummary>();
    public ObservableCollection<StatusCount> StatusCounts { get; } = new ObservableCollection<StatusCount>();

    public bool HasRecent => Recent.Count > 0;
    public string SessionsDirectory { get; private set; } = "";

    public override Task ActivateAsync()
    {
        return RefreshCommand.ExecuteAsync();
    }

    private async Task LoadAsync()
    {
        StatusCounts.Clear();
        foreach (var group in Workspace.Registry.Capabilities.GroupBy(c => c.Status).OrderBy(g => g.Key))
        {
            StatusCounts.Add(new StatusCount(group.Key, group.Count()));
        }

        var sessions = await Api.ListSessionsAsync();
        Recent.Clear();
        foreach (var session in sessions.Sessions.Take(3))
        {
            Recent.Add(session);
        }

        SessionsDirectory = sessions.Directory;
        OnPropertyChanged(nameof(HasRecent));
        OnPropertyChanged(nameof(SessionsDirectory));
    }
}
