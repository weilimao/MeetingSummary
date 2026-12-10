export namespace main {
	
	export class DesktopBridgeInfo {
	    control_url: string;
	    token: string;
	
	    static createFrom(source: any = {}) {
	        return new DesktopBridgeInfo(source);
	    }
	
	    constructor(source: any = {}) {
	        if ('string' === typeof source) source = JSON.parse(source);
	        this.control_url = source["control_url"];
	        this.token = source["token"];
	    }
	}

}

export namespace sidecar {
	
	export class Status {
	    ready: boolean;
	    url: string;
	    port: number;
	    error: string;
	
	    static createFrom(source: any = {}) {
	        return new Status(source);
	    }
	
	    constructor(source: any = {}) {
	        if ('string' === typeof source) source = JSON.parse(source);
	        this.ready = source["ready"];
	        this.url = source["url"];
	        this.port = source["port"];
	        this.error = source["error"];
	    }
	}

}

