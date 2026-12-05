"""
THE isolation boundary for group data -- the collab equivalent of
`Paper.objects.filter(user=request.user)`.

Every collab view gets its objects through these helpers. Anything outside the
caller's groups raises Http404 (not 403), so group/collection/comment ids can't
be enumerated -- same rule as personal papers (Section 5.3.2).

Note: site staff get NO extra API visibility here. Site-wide moderation happens
in Django admin (collab/admin.py), which is a separate, audited interface.
"""
from django.http import Http404

from .models import Collection, Comment, Membership, ResearchGroup


def my_groups(user):
    return ResearchGroup.objects.filter(memberships__user=user)


def membership_or_404(user, group_id):
    m = Membership.objects.select_related("group").filter(user=user, group_id=group_id).first()
    if m is None:
        raise Http404
    return m


def visible_collections(user):
    return Collection.objects.filter(group__memberships__user=user)


def visible_comments(user):
    return Comment.objects.filter(collection__group__memberships__user=user)


def is_group_owner(user, group):
    return Membership.objects.filter(user=user, group=group, role=Membership.OWNER).exists()
