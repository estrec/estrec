\name{add_digest}
\alias{add_digest}
\alias{check_digest}
\title{Set or check a record's core digest}
\description{
\code{meta.core_digest} (spec 7.2) is a SHA-256 hash of the record's result sections (meta,
specification, metrics, parameters and structures) that lets a reader check whether the results
were edited after the record was written. \code{to_estimation} sets it. A record built or
changed by hand (for example, a mediation record made from a regression's record, with its
parameters replaced) needs it set again with \code{add_digest}, or validators warn that it
does not match. \code{check_digest} tells whether a record's digest matches it.
}
\usage{
add_digest(record)

check_digest(record)
}
\arguments{
\item{record}{an estimation record.}
}
\value{
\code{add_digest}: the record with \code{meta.core_digest} set. \code{check_digest}:
\code{TRUE} if the digest matches, \code{FALSE} if not, \code{NA} if the record has none.
}
\note{Needs the \pkg{openssl} package. Same as \code{estrec.add_digest} and
\code{estrec.check_digest} in the Python package.}
\examples{
if (requireNamespace("openssl", quietly = TRUE)) {
  rec <- to_estimation(lm(mpg ~ wt, data = mtcars))
  check_digest(rec)                       # TRUE
  rec$parameters[[2]]$estimate <- 0
  check_digest(rec)                       # FALSE
  check_digest(add_digest(rec))           # TRUE
}
}
