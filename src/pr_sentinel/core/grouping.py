"""Logical change grouping using dependency edges and directory cohesion."""

from __future__ import annotations

import posixpath

from pr_sentinel.core.models import ChangeGroup, DependencyEdge


def group_related_files(
    file_paths: list[str],
    edges: list[DependencyEdge],
    *,
    max_group_files: int = 12,
) -> list[ChangeGroup]:
    """Cluster files via union-find over dependency edges, splitting huge clusters cleanly."""
    ordered = sorted(set(file_paths))
    if not ordered:
        return []
    path_set = set(ordered)
    parent: dict[str, str] = {p: p for p in ordered}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            if ra < rb:
                parent[rb] = ra
            else:
                parent[ra] = rb

    for edge in edges:
        if edge.source_file in path_set and edge.target_file in path_set:
            union(edge.source_file, edge.target_file)

    components: dict[str, list[str]] = {}
    for p in ordered:
        components.setdefault(find(p), []).append(p)

    # Map every file to its final group ID for recording cross-group references.
    raw_groups: list[tuple[str, list[str]]] = []
    for members in components.values():
        if len(members) <= max_group_files:
            label = posixpath.dirname(members[0]) or "root"
            raw_groups.append((label, members))
        else:
            # Split oversized connected blob by parent directory first, then bounded chunks.
            by_dir: dict[str, list[str]] = {}
            for m in members:
                by_dir.setdefault(posixpath.dirname(m) or "root", []).append(m)
            for d, dir_members in sorted(by_dir.items()):
                for i in range(0, len(dir_members), max_group_files):
                    raw_groups.append((d, dir_members[i : i + max_group_files]))

    raw_groups.sort(key=lambda item: item[1][0])
    file_to_group: dict[str, str] = {}
    groups: list[ChangeGroup] = []
    for idx, (label, members) in enumerate(raw_groups, start=1):
        gid = f"grp-{idx:03d}"
        for m in members:
            file_to_group[m] = gid
        groups.append(ChangeGroup(group_id=gid, label=label, file_paths=members))

    # Populate cross-group interface references so cross-file analysis never goes blind!
    group_map = {g.group_id: g for g in groups}
    for edge in edges:
        ga = file_to_group.get(edge.source_file)
        gb = file_to_group.get(edge.target_file)
        if ga and gb and ga != gb:
            if gb not in group_map[ga].cross_group_refs:
                group_map[ga].cross_group_refs.append(gb)
            if ga not in group_map[gb].cross_group_refs:
                group_map[gb].cross_group_refs.append(ga)

    return groups
