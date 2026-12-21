/**
 * Where to get BuildSocial's source code. The licence (AGPL-3.0, section 13) asks that everyone using the app over
 * the web is offered its source, so the app links here from the sidebar, the account sheet and the sign-in page.
 *
 * A production build is given the commit it was built from (VITE_SOURCE_COMMIT, set by the Docker build), so the
 * link points at exactly the code that is running; a local build links to the repository's main branch.
 */
const REPO = 'https://github.com/SaharshGit/build-social'
const commit = import.meta.env.VITE_SOURCE_COMMIT as string | undefined

export const SOURCE_URL = commit && /^[0-9a-f]{7,40}$/.test(commit) ? `${REPO}/tree/${commit}` : REPO

export const SOURCE_NOTE = 'BuildSocial is open source (AGPL-3.0)'
