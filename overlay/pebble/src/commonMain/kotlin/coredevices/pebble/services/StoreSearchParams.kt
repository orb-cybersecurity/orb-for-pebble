package coredevices.pebble.services

import com.algolia.client.model.search.SearchParamsObject
import com.algolia.client.model.search.TagFilters

/** Every search of an app store. [SearchParamsObject.analytics] is on when a request leaves it out. */
internal fun storeSearchParams(
    query: String,
    tagFilters: TagFilters? = null,
    page: Int? = null,
    hitsPerPage: Int? = null,
) = SearchParamsObject(
    query = query,
    tagFilters = tagFilters,
    page = page,
    hitsPerPage = hitsPerPage,
    analytics = false,
    clickAnalytics = false,
)
