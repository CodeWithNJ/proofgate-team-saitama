$ErrorActionPreference = 'Stop'
# Run from the cloned main repository. Creates sibling worktrees; refuses existing paths.
$repo = (git rev-parse --show-toplevel).Trim()
if ($LASTEXITCODE -ne 0) { throw 'Not a Git repository' }
$parent = Split-Path $repo -Parent
$pods = @('1-sandbox','2-chaos','3-firewall','4-regression','5-ui','6-deploy')
foreach ($pod in $pods) {
  $branch = "pod/$pod"
  $dest = Join-Path $parent "proofgate-pod-$pod"
  if (Test-Path $dest) { throw "Worktree already exists: $dest" }
  git show-ref --verify --quiet "refs/heads/$branch"
  if ($LASTEXITCODE -eq 0) { git worktree add $dest $branch }
  else { git worktree add -b $branch $dest main }
  if ($LASTEXITCODE -ne 0) { throw "Could not create worktree $branch" }
}
git worktree list
