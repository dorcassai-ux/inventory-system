from django.contrib import messages
from django.shortcuts import redirect, render

from sales.permissions import manager_backoffice_required


@manager_backoffice_required
def index(request):
    """Reports home — manager back office only."""
    return render(request, 'reports/index.html', {
        'title': 'Reports',
    })
